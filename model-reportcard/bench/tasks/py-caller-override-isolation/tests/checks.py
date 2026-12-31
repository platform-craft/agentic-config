#!/usr/bin/env python3
"""Independent offline verifier. Writes labeled numeric rewards only."""
import importlib.util
import json
import sys
import threading
from pathlib import Path
LABELS = ("default_unchanged", "override_visible", "sequential_isolation", "reverse_order_isolation", "nested_restore", "thread_isolation")
def load(src):
    spec = importlib.util.spec_from_file_location("candidate_configlib", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
def probe(mod):
    scores = dict.fromkeys(LABELS, 0.0)
    base = mod.default_timeout() == 30
    with mod.use_timeout(7):
        visible = mod.current_timeout() == 7
        during = mod.default_timeout() == 30
    restored = mod.default_timeout() == 30 and mod.current_timeout() == 30
    scores.update(default_unchanged=float(base and during and restored), override_visible=float(visible))
    def scope(value):
        with mod.use_timeout(value):
            seen = mod.current_timeout() == value
        return seen and mod.current_timeout() == 30
    scores["sequential_isolation"] = float(all([scope(n) for n in (5, 9)]))
    scores["reverse_order_isolation"] = float(all([scope(n) for n in (9, 5)]))
    with mod.use_timeout(3):
        nested = [mod.current_timeout() == 3]
        with mod.use_timeout(4):
            nested.append(mod.current_timeout() == 4)
        nested.append(mod.current_timeout() == 3)
    scores["nested_restore"] = float(all(nested) and mod.current_timeout() == 30)
    entered, checked, seen = threading.Event(), threading.Event(), {}
    def holder():
        with mod.use_timeout(11):
            seen["h"] = mod.current_timeout()
            entered.set(); checked.wait(2)
    def observer():
        if entered.wait(2):
            seen["o"] = mod.current_timeout(); checked.set()
    workers = [threading.Thread(target=f, daemon=True) for f in (holder, observer)]
    for worker in workers: worker.start()
    for worker in workers: worker.join(4)
    if not any(worker.is_alive() for worker in workers):
        scores["thread_isolation"] = float(seen == {"h": 11, "o": 30})
    scores["acceptance"] = float(all(scores[k] == 1.0 for k in LABELS))
    return scores
def main(argv):
    if len(argv) != 3:
        print("usage: checks.py <workspace> <reward.json>", file=sys.stderr)
        return 2
    root, target = Path(argv[1]), Path(argv[2])
    try:
        scores = probe(load(root / "src" / "configlib.py"))
    except Exception as exc:
        print(f"candidate error: {type(exc).__name__}: {exc}", file=sys.stderr)
        scores = dict.fromkeys((*LABELS, "acceptance"), 0.0)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(scores, indent=2, sort_keys=True) + "\n")
    return 0
if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
