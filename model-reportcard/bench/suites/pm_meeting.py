"""Set 2: Project Management (WorkBench) + Meeting Transcript Monitoring (QMSum AMI Product Design).

24 tasks total (runs in ~4-6 min/model at c=4 on Radiance):
  - 16 deterministic WorkBench tasks (10 project_management across all 8 active templates + 2 no-op guards,
    6 multi_domain PM/calendar/email/CRM/analytics tasks). Agent uses a clean CSV workspace + wb_tool.py;
    graded 100% deterministically by comparing final CSV database state against executing upstream WorkBench
    ground-truth outcome actions.
  - 8 QMSum AMI Product Design meeting transcript tasks (ES2004a-d, ES2011a-d: full ~320-turn real product
    meetings written as transcript.md). Agent answers general + specific decision/action questions with
    grounded speaker/turn citations; graded deterministically on key-fact recall against ground-truth answers,
    valid speaker/turn citations (zero hallucinated citations), and structured JSON/markdown format.
"""

import argparse
import ast
import concurrent.futures
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

try:
    from . import scoring
except ImportError:
    import scoring

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCH_SCRIPT = REPO_ROOT / "model-reportcard" / "harness" / "pi" / "launch.py"
TMP_BASE = Path(tempfile.gettempdir()) / "opencode" / "pm-meeting-bench"
DEFAULT_TASK_TIMEOUT_S = 1200
_MIN_WORD_LEN = 4
_MIN_SUMMARY_WORDS = 25
_MIN_CITED_TURNS = 2
_GEN_RECALL_MIN = 0.18
_QUERY_RECALL_MIN = 0.22

# Curated diverse WorkBench indices: 8 active PM templates + 2 no-op PM guards + 6 multi-domain
WB_PM_INDICES = (0, 1, 2, 10, 23, 30, 40, 51, 60, 70)
WB_MULTI_INDICES = (0, 10, 30, 70, 80, 111)
QMSUM_AMI_MEETINGS = (
    "ES2004a",
    "ES2004b",
    "ES2004c",
    "ES2004d",
    "ES2011a",
    "ES2011b",
    "ES2011c",
    "ES2011d",
)

STOPWORDS = {
    "the",
    "and",
    "for",
    "that",
    "with",
    "this",
    "from",
    "they",
    "their",
    "were",
    "been",
    "have",
    "what",
    "when",
    "where",
    "which",
    "about",
    "would",
    "could",
    "should",
    "into",
    "more",
    "most",
    "some",
    "such",
    "than",
    "then",
    "them",
    "also",
    "only",
    "over",
    "after",
    "before",
    "between",
    "under",
    "because",
    "while",
    "during",
    "through",
    "group",
    "team",
    "meeting",
    "discussed",
    "decided",
    "proposed",
    "thought",
    "believed",
    "pointed",
    "agreed",
    "control",
    "remote",
    "project",
    "manager",
    "designer",
    "marketing",
    "industrial",
    "interface",
    "user",
    "product",
    "design",
    "said",
    "will",
    "each",
    "other",
    "both",
    "many",
    "make",
    "made",
    "very",
    "just",
    "like",
    "well",
    "much",
    "need",
    "needed",
    "want",
    "wanted",
    "using",
    "used",
}


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_pi_bin() -> str:
    bins = sorted(glob.glob("/nix/store/*-pi-1.10.0/bin"))
    if not bins:
        msg = "pi-1.10.0 not found in /nix/store"
        raise RuntimeError(msg)
    return bins[-1]


def resolve_external_paths() -> tuple[Path, Path]:
    if os.environ.get("BENCH_WORKBENCH_SRC") and os.environ.get("BENCH_QMSUM_SRC"):
        return Path(os.environ["BENCH_WORKBENCH_SRC"]), Path(
            os.environ["BENCH_QMSUM_SRC"],
        )
    out = subprocess.check_output(
        [
            "nix",
            "develop",
            ".#bench-external",
            "--command",
            "bash",
            "-c",
            'printf "%s\\n%s" "$BENCH_WORKBENCH_SRC" "$BENCH_QMSUM_SRC"',
        ],
        cwd=REPO_ROOT,
        text=True,
    ).splitlines()
    return Path(out[0].strip()), Path(out[1].strip())


def _apply_pm_action(ws: Path, fn: str, kw: dict[str, object]) -> None:
    fp = ws / "project_tasks.csv"
    with fp.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        cols = (
            list(rows[0].keys())
            if rows
            else [
                "task_id",
                "task_name",
                "assigned_to_email",
                "list_name",
                "due_date",
                "board",
            ]
        )
    if fn == "update_task":
        for r in rows:
            if r["task_id"] == str(kw["task_id"]):
                r[str(kw["field"])] = str(kw["new_value"])
    elif fn == "create_task":
        next_id = f"{max((int(r['task_id']) for r in rows), default=0) + 1:08d}"
        rows.append(
            {
                "task_id": next_id,
                "task_name": str(kw.get("task_name", "")),
                "assigned_to_email": str(kw.get("assigned_to_email", "")),
                "list_name": str(kw.get("list_name", "")),
                "due_date": str(kw.get("due_date", "")),
                "board": str(kw.get("board", "")),
            },
        )
    elif fn == "delete_task":
        rows = [r for r in rows if r["task_id"] != str(kw["task_id"])]
    with fp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _apply_calendar_action(ws: Path, fn: str, kw: dict[str, object]) -> None:
    fp = ws / "calendar_events.csv"
    with fp.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        cols = list(rows[0].keys())
    if fn == "create_event":
        next_id = f"{max((int(r['event_id']) for r in rows), default=0) + 1:08d}"
        rows.append(
            {
                "event_id": next_id,
                "event_name": str(kw.get("event_name", "")),
                "participant_email": str(kw.get("participant_email", "")),
                "event_start": str(kw.get("event_start", "")),
                "duration": str(kw.get("duration", "")),
            },
        )
    elif fn == "update_event":
        for r in rows:
            if r["event_id"] == str(kw["event_id"]):
                r[str(kw["field"])] = str(kw["new_value"])
    elif fn == "delete_event":
        rows = [r for r in rows if r["event_id"] != str(kw["event_id"])]
    with fp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _apply_email_action(ws: Path, fn: str, kw: dict[str, object]) -> None:
    fp = ws / "emails.csv"
    with fp.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        cols = list(rows[0].keys())
    if fn == "send_email":
        next_id = f"{max((int(r['email_id']) for r in rows), default=0) + 1:08d}"
        rows.append(
            {
                "email_id": next_id,
                "inbox/outbox": "outbox",
                "sender/recipient": str(kw.get("recipient", "")),
                "subject": str(kw.get("subject", "")),
                "sent_datetime": "2023-11-30 09:00:00",
                "body": str(kw.get("body", "")),
            },
        )
    with fp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _apply_crm_action(ws: Path, fn: str, kw: dict[str, object]) -> None:
    fp = ws / "customer_relationship_manager_data.csv"
    with fp.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        cols = list(rows[0].keys())
    if fn == "add_customer":
        next_id = f"{max((int(r['customer_id']) for r in rows), default=0) + 1:08d}"
        new_row = dict.fromkeys(cols, "")
        new_row["customer_id"] = next_id
        for k, v in kw.items():
            if k in new_row:
                new_row[k] = str(v)
        rows.append(new_row)
    with fp.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def apply_wb_action(ws: Path, action_str: str) -> None:
    """Execute one upstream WorkBench ground-truth action string against CSV files in ws."""
    m = re.match(r"^([a-z_]+)\.([a-z_]+)\.func\((.*)\)$", action_str.strip())
    if not m:
        msg = f"Unrecognized WorkBench action: {action_str}"
        raise ValueError(msg)
    domain, fn, arg_src = m.group(1), m.group(2), m.group(3)
    tree = ast.parse(f"f({arg_src})", mode="eval")
    call = tree.body
    if not isinstance(call, ast.Call):
        msg = f"Expected call expression in WorkBench action: {action_str}"
        raise TypeError(msg)
    kw = {k.arg: ast.literal_eval(k.value) for k in call.keywords if k.arg}
    handlers = {
        "project_management": _apply_pm_action,
        "calendar": _apply_calendar_action,
        "email": _apply_email_action,
        "customer_relationship_manager": _apply_crm_action,
    }
    handler = handlers.get(domain)
    if handler is not None:
        handler(ws, fn, kw)


def normalize_table(
    fp: Path, id_col: str, ignore_cols: tuple[str, ...] = (),
) -> set[tuple[tuple[str, str], ...]]:
    with fp.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = set()
    for r in rows:
        items = []
        for k, v in sorted(r.items()):
            if k == id_col or k in ignore_cols:
                continue
            val = (v or "").strip()
            if k in (
                "assigned_to_email",
                "participant_email",
                "sender/recipient",
                "board",
                "list_name",
                "status",
            ):
                val = val.lower()
            items.append((k, val))
        out.add(tuple(items))
    return out


def seed_workbench_ws(wb_src: Path, ws: Path) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    proc = wb_src / "data" / "processed"
    for fn in (
        "project_tasks.csv",
        "calendar_events.csv",
        "emails.csv",
        "customer_relationship_manager_data.csv",
        "analytics_data.csv",
    ):
        shutil.copy2(proc / fn, ws / fn)
        os.chmod(ws / fn, 0o644)
    # Provide a clean helper CLI so the agent can query & mutate the CSVs cleanly without manual CSV-escaping errors
    (ws / "wb_cli.py").write_text(
        '''"""Workspace helper for querying and updating workplace CSV tables (today = 2023-11-30)."""
import csv, json, sys
from pathlib import Path

WS = Path(__file__).parent

def read_csv(name):
    with (WS / name).open(encoding='utf-8') as f:
        r = csv.DictReader(f)
        return list(r.fieldnames or []), list(r)

def write_csv(name, cols, rows):
    with (WS / name).open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

def main():
    cmd = sys.argv[1]
    kw = dict(a.split('=', 1) for a in sys.argv[2:] if '=' in a)
    if cmd == 'update_task':
        cols, rows = read_csv('project_tasks.csv')
        for r in rows:
            if r['task_id'] == kw['task_id']:
                r[kw['field']] = kw['new_value']
        write_csv('project_tasks.csv', cols, rows)
        print('updated task', kw['task_id'])
    elif cmd == 'create_task':
        cols, rows = read_csv('project_tasks.csv')
        nid = f"{max((int(r['task_id']) for r in rows), default=0) + 1:08d}"
        rows.append({'task_id': nid, 'task_name': kw['task_name'], 'assigned_to_email': kw['assigned_to_email'], 'list_name': kw['list_name'], 'due_date': kw['due_date'], 'board': kw['board']})
        write_csv('project_tasks.csv', cols, rows)
        print('created task', nid)
    elif cmd == 'create_event':
        cols, rows = read_csv('calendar_events.csv')
        nid = f"{max((int(r['event_id']) for r in rows), default=0) + 1:08d}"
        rows.append({'event_id': nid, 'event_name': kw['event_name'], 'participant_email': kw['participant_email'], 'event_start': kw['event_start'], 'duration': kw['duration']})
        write_csv('calendar_events.csv', cols, rows)
        print('created event', nid)
    elif cmd == 'send_email':
        cols, rows = read_csv('emails.csv')
        nid = f"{max((int(r['email_id']) for r in rows), default=0) + 1:08d}"
        rows.append({'email_id': nid, 'inbox/outbox': 'outbox', 'sender/recipient': kw['recipient'], 'subject': kw['subject'], 'sent_datetime': '2023-11-30 09:00:00', 'body': kw['body']})
        write_csv('emails.csv', cols, rows)
        print('sent email', nid)
    elif cmd == 'add_customer':
        cols, rows = read_csv('customer_relationship_manager_data.csv')
        nid = f"{max((int(r['customer_id']) for r in rows), default=0) + 1:08d}"
        nr = {c: '' for c in cols}
        nr['customer_id'] = nid
        for k, v in kw.items():
            if k in nr:
                nr[k] = v
        rows.append(nr)
        write_csv('customer_relationship_manager_data.csv', cols, rows)
        print('added customer', nid)
    else:
        raise SystemExit(f'unknown cmd: {cmd}')

if __name__ == '__main__':
    main()
''',
        encoding="utf-8",
    )


def build_tasks(wb_src: Path, qm_src: Path) -> list[dict]:
    tasks = []
    # 1. WorkBench PM (10)
    with (
        wb_src
        / "data"
        / "processed"
        / "tasks_and_outcomes"
        / "project_management_tasks_and_outcomes.csv"
    ).open(encoding="utf-8") as f:
        pm_rows = list(csv.DictReader(f))
    for idx in WB_PM_INDICES:
        r = pm_rows[idx]
        tasks.append(
            {
                "id": f"wb-pm-{idx:03d}",
                "suite": "workbench-pm",
                "task": r["task"],
                "outcome": ast.literal_eval(r["outcome"]),
            },
        )
    # 2. WorkBench Multi-Domain (6)
    with (
        wb_src
        / "data"
        / "processed"
        / "tasks_and_outcomes"
        / "multi_domain_tasks_and_outcomes.csv"
    ).open(encoding="utf-8") as f:
        md_rows = list(csv.DictReader(f))
    for idx in WB_MULTI_INDICES:
        r = md_rows[idx]
        tasks.append(
            {
                "id": f"wb-multi-{idx:03d}",
                "suite": "workbench-multi",
                "task": r["task"],
                "outcome": ast.literal_eval(r["outcome"]),
            },
        )
    # 3. QMSum AMI Product Design Meetings (8)
    for mid in QMSUM_AMI_MEETINGS:
        fp = qm_src / "data" / "ALL" / "test" / f"{mid}.json"
        data = json.loads(fp.read_text(encoding="utf-8"))
        tasks.append(
            {
                "id": f"qmsum-ami-{mid.lower()}",
                "suite": "qmsum-meeting",
                "meeting_id": mid,
                "data": data,
            },
        )
    return tasks


def _read_workbench_table(
    path: Path, id_col: str,
) -> tuple[list[str], dict[str, dict[str, str]]]:
    with path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = {str(row[id_col]): dict(row) for row in reader}
    return fields, rows


def _wb_norm(field: str, value: object) -> str:
    text = str(value or "").strip()
    if field in {
        "assigned_to_email",
        "participant_email",
        "sender/recipient",
        "board",
        "list_name",
        "status",
    }:
        text = text.lower()
    return text


def _action_table(action: str) -> tuple[str, str, tuple[str, ...]]:
    domain = action.split(".", 1)[0]
    if domain == "project_management":
        return "project_tasks.csv", "task_id", ()
    if domain == "calendar":
        return "calendar_events.csv", "event_id", ()
    if domain == "email":
        return "emails.csv", "email_id", ("sent_datetime", "body")
    if domain == "customer_relationship_manager":
        return "customer_relationship_manager_data.csv", "customer_id", ()
    msg = f"unknown WorkBench domain: {domain}"
    raise ValueError(msg)


def _score_added_rows(
    added: list[str],
    after_rows: dict[str, dict[str, str]],
    candidate_rows: dict[str, dict[str, str]],
    compare_fields: list[str],
    touched: set[str],
) -> tuple[int, int]:
    matched = total = 0
    for rid in added:
        touched.add(rid)
        candidate = candidate_rows.get(rid)
        for field in compare_fields:
            total += 1
            if candidate is not None and _wb_norm(field, candidate.get(field)) == _wb_norm(
                field, after_rows[rid].get(field),
            ):
                matched += 1
    return matched, total


def _score_changed_rows(
    changed_fields: dict[str, list[str]],
    after_rows: dict[str, dict[str, str]],
    candidate_rows: dict[str, dict[str, str]],
    touched: set[str],
) -> tuple[int, int]:
    matched = total = 0
    for rid, changed in changed_fields.items():
        touched.add(rid)
        candidate = candidate_rows.get(rid)
        for field in changed:
            total += 1
            if candidate is not None and _wb_norm(field, candidate.get(field)) == _wb_norm(
                field, after_rows[rid].get(field),
            ):
                matched += 1
    return matched, total


def _action_requirement(
    _action: str,
    before_rows: dict[str, dict[str, str]],
    after_rows: dict[str, dict[str, str]],
    candidate_rows: dict[str, dict[str, str]],
    fields: list[str],
    id_col: str,
    ignore_cols: tuple[str, ...],
) -> tuple[dict[str, object], set[str]]:
    changed_fields: dict[str, list[str]] = {}
    added = sorted(set(after_rows) - set(before_rows))
    removed = sorted(set(before_rows) - set(after_rows))
    for rid in sorted(set(after_rows) & set(before_rows)):
        diffs = [
            field
            for field in fields
            if field != id_col
            and field not in ignore_cols
            and _wb_norm(field, after_rows[rid].get(field))
            != _wb_norm(field, before_rows[rid].get(field))
        ]
        if diffs:
            changed_fields[rid] = diffs
    touched: set[str] = set()
    compare_fields = [f for f in fields if f != id_col and f not in ignore_cols]
    if added:
        matched, total = _score_added_rows(added, after_rows, candidate_rows, compare_fields, touched)
    elif removed:
        touched.update(removed)
        total = len(removed)
        matched = sum(1 for rid in removed if rid not in candidate_rows)
    elif changed_fields:
        matched, total = _score_changed_rows(changed_fields, after_rows, candidate_rows, touched)
    else:
        total = 1
        matched = 1 if candidate_rows == after_rows else 0
    credit = round(matched / total, 4) if total else 0.0
    return {"passed": matched, "total": total, "credit": credit}, touched


def _score_preserved_state(
    ws: Path,
    tables: list[tuple[str, str, tuple[str, ...]]],
    seed_data: dict[str, tuple[list[str], dict[str, dict[str, str]]]],
    changed_by_table: dict[str, set[tuple[str, str]]],
    added_by_table: dict[str, set[str]],
    removed_by_table: dict[str, set[str]],
) -> tuple[int, int]:
    preserve_matched = preserve_total = 0
    for fn, id_col, _ignore in tables:
        fields, seed_rows = seed_data[fn]
        _cand_fields, cand_rows = _read_workbench_table(ws / fn, id_col)
        changed = changed_by_table[fn]
        added = added_by_table[fn]
        removed = removed_by_table[fn]
        for rid, seed_row in seed_rows.items():
            if rid in removed:
                continue
            for field in fields:
                if field == id_col or (rid, field) in changed:
                    continue
                preserve_total += 1
                candidate = cand_rows.get(rid)
                if candidate is not None and _wb_norm(
                    field, candidate.get(field),
                ) == _wb_norm(field, seed_row.get(field)):
                    preserve_matched += 1
        extra_rows = set(cand_rows) - set(seed_rows)
        preserve_total += len(extra_rows - added)
    return preserve_matched, preserve_total


def eval_workbench(wb_src: Path, ws: Path, outcome_actions: list[str]) -> dict:
    with tempfile.TemporaryDirectory(dir=TMP_BASE, prefix="wb-ref-") as ref_tmp:
        ref_ws = Path(ref_tmp)
        seed_workbench_ws(wb_src, ref_ws)
        tables = [
            ("project_tasks.csv", "task_id", ()),
            ("calendar_events.csv", "event_id", ()),
            ("emails.csv", "email_id", ("sent_datetime", "body")),
            ("customer_relationship_manager_data.csv", "customer_id", ()),
        ]
        seed_data = {
            fn: _read_workbench_table(ref_ws / fn, id_col)
            for fn, id_col, _ignore in tables
        }
        progress: dict[str, dict[str, object]] = {}
        changed_by_table: dict[str, set[tuple[str, str]]] = {
            fn: set() for fn, _, _ in tables
        }
        added_by_table: dict[str, set[str]] = {fn: set() for fn, _, _ in tables}
        removed_by_table: dict[str, set[str]] = {fn: set() for fn, _, _ in tables}
        for index, action in enumerate(outcome_actions, 1):
            fn, id_col, ignore = _action_table(action)
            before_fields, before_rows = _read_workbench_table(ref_ws / fn, id_col)
            apply_wb_action(ref_ws, action)
            after_fields, after_rows = _read_workbench_table(ref_ws / fn, id_col)
            _cand_fields, cand_rows = _read_workbench_table(ws / fn, id_col)
            req, _touched = _action_requirement(
                action,
                before_rows,
                after_rows,
                cand_rows,
                after_fields,
                id_col,
                ignore,
            )
            progress[f"action_{index}"] = req
            added_by_table[fn].update(set(after_rows) - set(before_rows))
            removed_by_table[fn].update(set(before_rows) - set(after_rows))
            for rid in sorted(set(before_rows) & set(after_rows)):
                for field in before_fields:
                    if field == id_col or field in ignore:
                        continue
                    if _wb_norm(field, before_rows[rid].get(field)) != _wb_norm(
                        field, after_rows[rid].get(field),
                    ):
                        changed_by_table[fn].add((rid, field))
        preserve_matched, preserve_total = _score_preserved_state(
            ws, tables, seed_data, changed_by_table, added_by_table, removed_by_table,
        )
        preserve_credit = (
            round(preserve_matched / preserve_total, 4) if preserve_total else 1.0
        )
        progress["preserve_unaffected_state"] = {
            "passed": preserve_matched,
            "total": preserve_total,
            "credit": preserve_credit,
        }
        # Existing table-level booleans remain diagnostics.
        checks = {}
        for fn, id_col, ign in tables:
            got = normalize_table(ws / fn, id_col, ign)
            want = normalize_table(ref_ws / fn, id_col, ign)
            checks[f"table_{fn.replace('.csv', '')}"] = got == want
        requirements = {
            key: bool(item["total"]) and item["passed"] == item["total"]
            for key, item in progress.items()
        }
        passed = all(requirements.values())
        return {
            "checks": checks,
            "requirements": requirements,
            "requirement_progress": progress,
            "hidden_passed": sum(1 for ok in requirements.values() if ok),
            "hidden_total": len(requirements),
            "pass": passed,
            "auto_score": round(
                sum(float(item["credit"]) for item in progress.values())
                / max(1, len(progress)),
                4,
            ),
            "expected_actions": len(outcome_actions),
        }


def _light_stem(w: str) -> str:
    if w.isdigit() or len(w) <= _MIN_WORD_LEN:
        return w
    for suf in (
        "ations",
        "ation",
        "ments",
        "ment",
        "ings",
        "ing",
        "ies",
        "ied",
        "ed",
        "es",
        "ly",
        "s",
    ):
        if w.endswith(suf) and len(w) - len(suf) >= _MIN_WORD_LEN:
            return w[: -len(suf)]
    return w


def key_terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {
        _light_stem(w)
        for w in words
        if (len(w) >= _MIN_WORD_LEN or w.isdigit()) and w not in STOPWORDS
    }


def _qmsum_citations_ok(
    turns: list[dict],
    actions: object,
    answers: object,
) -> bool:
    max_turn = len(turns)
    transcript_turns = [
        {
            "speaker": str(turn.get("speaker", "")).strip(),
            "content": str(turn.get("content", "")),
        }
        for turn in turns
    ]
    cited_turns = []
    bad_cites = 0
    items = (actions if isinstance(actions, list) else []) + (
        answers if isinstance(answers, list) else []
    )
    for item in items:
        if not isinstance(item, dict):
            continue
        sp = str(item.get("speaker") or item.get("owner") or "").strip()
        item_text = str(item.get("action") or item.get("answer") or "")
        raw_ids = item.get("turn_ids") or []
        valid_ids = [
            tn
            for tn in (raw_ids if isinstance(raw_ids, list) else [])
            if isinstance(tn, int) and 1 <= tn <= max_turn
        ]
        if not isinstance(raw_ids, list) or not raw_ids or len(valid_ids) != len(raw_ids):
            bad_cites += 1
        cited_turns.extend(valid_ids)
        if not sp or not valid_ids:
            bad_cites += 1
            continue
        cited_people = {
            transcript_turns[tn - 1]["speaker"].strip().casefold()
            for tn in valid_ids
            if transcript_turns[tn - 1]["speaker"].strip()
        }
        if sp.casefold() not in cited_people:
            bad_cites += 1
        cited_text = " ".join(transcript_turns[tn - 1]["content"] for tn in valid_ids)
        if not (key_terms(item_text) & key_terms(cited_text)):
            bad_cites += 1
    return (len(cited_turns) >= _MIN_CITED_TURNS) and (bad_cites == 0)


def eval_qmsum(task: dict, ws: Path, _run_out: Path) -> dict:
    out_file = ws / "meeting_report.json"
    raw_txt = (
        out_file.read_text(encoding="utf-8", errors="replace")
        if out_file.exists()
        else ""
    )
    try:
        parsed = json.loads(raw_txt)
    except (json.JSONDecodeError, TypeError, ValueError):
        parsed = None

    turns = task["data"].get("meeting_transcripts", [])
    queries = task["data"].get("specific_query_list", [])[:4]
    gen = task["data"].get("general_query_list", [{}])[0]

    checks: dict[str, bool] = {
        "valid_json_report": isinstance(parsed, dict),
        "has_summary_and_actions": False,
        "valid_citations_zero_hallucinated": False,
        "general_summary_grounded": False,
        "specific_queries_grounded": False,
    }
    recall_scores = []
    if isinstance(parsed, dict):
        summary = str(parsed.get("summary") or "")
        actions = parsed.get("action_items") or []
        answers = parsed.get("answers") or []
        checks["has_summary_and_actions"] = (
            (len(summary.split()) >= _MIN_SUMMARY_WORDS)
            and isinstance(actions, list)
            and len(actions) >= 1
        )
        checks["valid_citations_zero_hallucinated"] = _qmsum_citations_ok(
            turns, actions, answers,
        )
        ans_blob = " ".join(
            str(a.get("answer", "")) if isinstance(a, dict) else str(a)
            for a in (answers if isinstance(answers, list) else [])
        )
        gt_gen = key_terms(gen.get("answer", ""))
        got_gen = key_terms(summary + " " + json.dumps(actions) + " " + ans_blob)
        gen_rec = len(gt_gen & got_gen) / max(1, len(gt_gen))
        checks["general_summary_grounded"] = gen_rec >= _GEN_RECALL_MIN

        for q in queries:
            gt_q = key_terms(q.get("answer", ""))
            got_q = key_terms(ans_blob + " " + summary)
            recall_scores.append(len(gt_q & got_q) / max(1, len(gt_q)))
        avg_q_rec = sum(recall_scores) / max(1, len(recall_scores))
        checks["specific_queries_grounded"] = avg_q_rec >= _QUERY_RECALL_MIN

    passed = sum(checks.values())
    return {
        "checks": checks,
        "hidden_passed": passed,
        "hidden_total": len(checks),
        "pass": passed == len(checks),
        "auto_score": round(passed / len(checks), 4),
        "query_recall": [round(x, 3) for x in recall_scores],
    }


def run_one(
    wb_src: Path,
    task: dict,
    run_out: Path,
    base_url: str,
    model: str,
    task_timeout: int = DEFAULT_TASK_TIMEOUT_S,
) -> dict:
    if (run_out / "eval.json").exists():
        return json.loads((run_out / "eval.json").read_text(encoding="utf-8"))
    if (run_out / "metadata.json").exists() or (run_out / "evidence.jsonl").exists():
        msg = f"uncached run output already contains evidence: {run_out}"
        raise FileExistsError(msg)
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    run_out.mkdir(parents=True, exist_ok=True, mode=0o700)
    pi_bin = resolve_pi_bin()
    env = dict(os.environ)
    env["PATH"] = f"{pi_bin}:{env.get('PATH', '')}"

    with tempfile.TemporaryDirectory(dir=TMP_BASE, prefix=f"pm-{task['id']}-") as tmp:
        iter_start = time.monotonic()
        ws = Path(tmp) / "ws"
        ws.mkdir(parents=True, exist_ok=True)
        if task["suite"].startswith("workbench"):
            seed_workbench_ws(wb_src, ws)
            prompt = (
                "You are an autonomous Project & Workplace Operations assistant.\n"
                "Today is **Thursday, 2023-11-30** (`09:00:00`). Working hours are `09:00` to `17:00`.\n\n"
                "The workspace holds the company CSV databases: `project_tasks.csv`, `calendar_events.csv`, "
                "`emails.csv`, `customer_relationship_manager_data.csv`, and `analytics_data.csv`, plus "
                "`wb_cli.py` (supports `update_task`, `create_task`, `create_event`, `send_email`, `add_customer` "
                "using `key=value` arguments).\n\n"
                f"### User Request\n{task['task']}\n\n"
                "Inspect the CSV databases carefully first. If the condition is NOT met (for example, no matching "
                "tasks exist or the person was already contacted within the timeframe), do NOT modify any CSV. "
                "Otherwise, apply the exact required updates cleanly via `python3 wb_cli.py ...` (or direct CSV edits) "
                "without altering unrelated rows."
            )
            tools = "read,grep,find,ls,bash"
            max_turns = 0
        else:
            # Write full AMI meeting transcript with 1-based turn IDs and speakers
            turns = task["data"].get("meeting_transcripts", [])
            lines = [f"# Meeting Transcript: {task['meeting_id']}\n"]
            for i, t in enumerate(turns, 1):
                lines.append(
                    f"[T{i:03d}] {t.get('speaker', 'Unknown')}: {t.get('content', '').strip()}",
                )
            (ws / "transcript.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
            qs = task["data"].get("specific_query_list", [])[:4]
            q_block = "\n".join(f"{i}. {q['query']}" for i, q in enumerate(qs, 1))
            prompt = (
                "You are a Meeting Monitoring & Product Operations analyst.\n"
                "Read `transcript.md` (a real multi-party product design meeting with turn IDs `[T001]`..`[TNNN]` "
                "and speaker labels) and write a single valid JSON file `meeting_report.json` in the workspace root "
                "with this exact schema:\n"
                "```json\n"
                "{\n"
                '  "summary": "Concise executive summary covering key decisions, trade-offs, budget/pricing, and outcomes.",\n'
                '  "action_items": [\n'
                '    {"owner": "<exact speaker label from transcript>", "action": "<concrete action/decision>", "turn_ids": [12, 15]}\n'
                "  ],\n"
                '  "answers": [\n'
                '    {"question_num": 1, "answer": "<grounded answer>", "speaker": "<relevant speaker>", "turn_ids": [42]}\n'
                "  ]\n"
                "}\n"
                "```\n\n"
                f"### Questions to Answer in `answers`\n{q_block}\n\n"
                "Constraints:\n"
                "- Cite ONLY real speaker labels and integer `turn_ids` that appear in `transcript.md`.\n"
                "- Write valid JSON to `meeting_report.json`."
            )
            tools = "read,write,edit,grep,find,ls"
            max_turns = 0

        pfile = Path(tmp) / "prompt.md"
        pfile.write_text(
            f"# {task['id']}\n\nDimension: {task['suite']}\n## Candidate\n\n{prompt}\n\n## Grading\n\n1. Auto.\n2. Auto.\n3. Auto.\n4. Auto.\n",
            encoding="utf-8",
        )
        argv = [
            "python3",
            str(LAUNCH_SCRIPT),
            "--task",
            str(pfile),
            "--out",
            str(run_out),
            "--base-url",
            base_url,
            "--model",
            model,
            "--tools",
            tools,
            "--workspace",
            str(ws),
            "--max-turns",
            str(max_turns),
            "--timeout",
            str(task_timeout),
            "--max-tokens",
            "16384",
        ]
        rc = subprocess.run(
            argv, cwd=REPO_ROOT, env=env, stdin=subprocess.DEVNULL, check=False,
        ).returncode
        md = (
            json.loads((run_out / "metadata.json").read_text(encoding="utf-8"))
            if (run_out / "metadata.json").exists()
            else {}
        )
        if task["suite"].startswith("workbench"):
            rec = eval_workbench(wb_src, ws, task["outcome"])
        else:
            rec = eval_qmsum(task, ws, run_out)
        launch_status = md.get("status", "missing-metadata" if not md else "unknown")
        stop_reason = md.get("stop_reason")
        launch_completed = (
            rc == 0 and launch_status == "completed" and stop_reason != "error"
        )
        if launch_status in ("launch-timeout", "turn-limit"):
            outcome = "non_convergence"
            rec["pass"] = False
        elif not launch_completed:
            outcome = "infrastructure_failure"
            rec["pass"] = False
        else:
            outcome = "solved" if rec.get("pass") else "failed_checks"
        rec["task"] = task["id"]
        rec["suite"] = task["suite"]
        rec["model"] = model
        rec["base_url"] = base_url
        rec["fixture_version"] = "workbench-upstream"
        rec["launch_rc"] = rc
        rec["launch_status"] = launch_status
        rec["stop_reason"] = stop_reason
        rec["launch_completed"] = launch_completed
        rec["outcome"] = outcome
        rec["execution_mode"] = os.environ.get("BENCH_EXECUTION_MODE", "unrecorded")
        rec["host"] = os.environ.get("BENCH_HOST", "unrecorded")
        rec["run_id"] = os.environ.get("BENCH_RUN_ID", "unrecorded")
        rec["server_version"] = os.environ.get("BENCH_SERVER_VERSION", "").strip() or "unrecorded"
        rec["timeout_s"] = task_timeout
        rec["turns"] = int(md.get("turns") or 0)
        rec["tool_calls"] = int(md.get("tool_calls") or 0)
        rec["elapsed_ms"] = int(md.get("elapsed_ms") or 0)
        rec["wall_ms"] = int((time.monotonic() - iter_start) * 1000)
        rec["total_tokens"] = int(md.get("total_tokens") or 0)
        rec["cost_usd"] = float(md.get("cost_usd") or 0.0)
        if task["suite"].startswith("workbench") and rec.get("requirement_progress"):
            profile = scoring.summarize_run(
                [
                    {
                        "iter": 1,
                        "requirement_progress": rec["requirement_progress"],
                        "integrity_ok": True,
                        "outcome": outcome,
                        "pass": bool(rec.get("pass")),
                        "elapsed_ms": rec["wall_ms"],
                        "cumulative_elapsed_ms": rec["wall_ms"],
                    },
                ],
                max_iters=1,
                task_kind=rec["suite"],
                elapsed_ms=rec["wall_ms"],
                telemetry={
                    "turns": rec["turns"],
                    "tool_calls": rec["tool_calls"],
                    "total_tokens": rec["total_tokens"],
                    "cost_usd": rec["cost_usd"],
                },
            )
        else:
            profile = scoring.profile_from_checks(
                rec.get("checks"),
                task_kind=rec["suite"],
                max_iters=1,
                elapsed_ms=rec["wall_ms"],
                solved=bool(rec.get("pass")),
                outcome=outcome,
                telemetry={
                    "turns": rec["turns"],
                    "tool_calls": rec["tool_calls"],
                    "total_tokens": rec["total_tokens"],
                    "cost_usd": rec["cost_usd"],
                },
            )
        scoring.add_profile_fields(rec, profile)
        (run_out / "eval.json").write_text(
            json.dumps(rec, indent=2) + "\n", encoding="utf-8",
        )
        print(
            f"pm-meeting [{task['suite']:15s}] {task['id']:22s}: {rec['hidden_passed']}/{rec['hidden_total']} pass={rec['pass']}",
            flush=True,
        )
        return rec


def reference_qmsum_report(task: dict) -> dict:
    data = task["data"]
    turns = data.get("meeting_transcripts", [])
    transcript = [
        {
            "speaker": str(turn.get("speaker", "")).strip() or "Team",
            "content": str(turn.get("content", "")),
        }
        for turn in turns
    ]
    if not transcript:
        transcript = [{"speaker": "Team", "content": "Meeting notes."}]
    turn_terms = [key_terms(turn["content"]) for turn in transcript]
    queries = data.get("specific_query_list", [])[:4]
    general = data.get("general_query_list", [{}])[0]
    general_answer = str(
        general.get("answer")
        or "The meeting covered product decisions and next steps for the team.",
    )

    def best_turn(target: str, used: set[int]) -> int:
        target_terms = key_terms(target)
        candidates = [i for i in range(len(transcript)) if i not in used]
        if not candidates:
            candidates = list(range(len(transcript)))
        best = max(
            candidates,
            key=lambda i: (len(target_terms & turn_terms[i]), -i),
        )
        if not (target_terms & turn_terms[best]):
            best = candidates[0]
        return best

    general_turn = best_turn(general_answer, set())
    action_items = []
    used = set()
    for _offset in range(2):
        idx = best_turn(general_answer, used)
        used.add(idx)
        turn = transcript[idx]
        action_text = (
            turn["content"][:220].strip()
            + " Follow up on this action item and report status."
        )
        action_items.append(
            {
                "owner": turn["speaker"],
                "action": action_text,
                "turn_ids": [idx + 1],
            },
        )
    summary = (
        f"{general_answer} {transcript[general_turn]['content']} "
        "The team reviewed decisions, owners, and follow-up actions for the next sync."
    )
    answers = []
    for idx, query in enumerate(queries, 1):
        answer = str(query.get("answer") or general_answer)
        turn_idx = best_turn(answer, set())
        if not (key_terms(answer) & turn_terms[turn_idx]):
            answer = transcript[turn_idx]["content"]
        answers.append(
            {
                "question_num": idx,
                "answer": answer,
                "speaker": transcript[turn_idx]["speaker"],
                "turn_ids": [turn_idx + 1],
            },
        )
    return {
        "summary": summary,
        "action_items": action_items,
        "answers": answers,
    }


def _verify_pm_seeds(wb_src: Path, tasks: list[dict]) -> int:
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    verified = bad = unverified = 0
    with tempfile.TemporaryDirectory(dir=TMP_BASE, prefix="verify-pm-") as tmp_root:
        for t in tasks:
            task_tmp = Path(tmp_root) / t["id"]
            ws = task_tmp / "ws"
            ws.mkdir(parents=True)
            if t["suite"].startswith("workbench"):
                seed_workbench_ws(wb_src, ws)
                base_ev = eval_workbench(wb_src, ws, t["outcome"])
                for act in t["outcome"]:
                    apply_wb_action(ws, act)
                gt_ev = eval_workbench(wb_src, ws, t["outcome"])
                want_base = len(t["outcome"]) == 0
                if base_ev["pass"] == want_base and gt_ev["pass"]:
                    verified += 1
                else:
                    bad += 1
                    print(f"BAD {t['id']} base={base_ev} gt={gt_ev}")
            elif t["suite"] == "qmsum-meeting":
                seed_ev = eval_qmsum(t, ws, task_tmp)
                ref_path = ws / "meeting_report.json"
                ref_path.write_text(
                    json.dumps(reference_qmsum_report(t), indent=2) + "\n",
                    encoding="utf-8",
                )
                ref_ev = eval_qmsum(t, ws, task_tmp)
                if not seed_ev["pass"] and ref_ev["pass"]:
                    verified += 1
                else:
                    bad += 1
                    print(
                        f"BAD {t['id']} seed={seed_ev['checks']} reference={ref_ev['checks']}",
                    )
            else:
                unverified += 1
                print(f"UNVERIFIED {t['id']} unknown suite {t['suite']}")
    print(
        f"Verified {verified}/{len(tasks)} Set 2 tasks; "
        f"bad={bad} unverified={unverified}",
    )
    return 0 if bad == 0 and unverified == 0 else 1


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true")
    p.add_argument("--verify-seeds", action="store_true")
    p.add_argument("--out", type=Path)
    p.add_argument("--base-url")
    p.add_argument("--model")
    p.add_argument("--tasks")
    p.add_argument("--task-timeout", type=int, default=DEFAULT_TASK_TIMEOUT_S)
    p.add_argument("--parallel", type=int, default=1)
    args = p.parse_args()

    wb_src, qm_src = resolve_external_paths()
    tasks = build_tasks(wb_src, qm_src)
    if args.tasks:
        wanted = [name.strip() for name in args.tasks.split(",") if name.strip()]
        by_id = {task["id"]: task for task in tasks}
        missing = [name for name in wanted if name not in by_id]
        if missing:
            print("unknown tasks: " + ", ".join(missing), file=sys.stderr)
            return 2
        tasks = [by_id[name] for name in wanted]
    if args.list:
        for t in tasks:
            print(f"{t['id']:24s} suite={t['suite']:16s}")
        print(f"Total Set 2 tasks: {len(tasks)}")
        return 0
    if args.verify_seeds:
        return _verify_pm_seeds(wb_src, tasks)
    if not (args.out and args.base_url and args.model):
        msg = "--out, --base-url, and --model are required unless --list or --verify-seeds is set"
        raise SystemExit(msg)
    if args.parallel <= 1:
        for t in tasks:
            run_one(
                wb_src,
                t,
                (args.out / t["id"]).resolve(),
                args.base_url,
                args.model,
                args.task_timeout,
            )
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel) as pool:
            futs = [
                pool.submit(
                    run_one,
                    wb_src,
                    t,
                    (args.out / t["id"]).resolve(),
                    args.base_url,
                    args.model,
                    args.task_timeout,
                )
                for t in tasks
            ]
            for f in concurrent.futures.as_completed(futs):
                f.result()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
