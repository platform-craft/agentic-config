"""Engine decisions for the cases that produced wrong stops or near misses in real runs."""

import time
import unittest

from agentic_watchdog.engine import DENY, MAX_TOOL_ARGS, ONCE, STOP, decide
from agentic_watchdog.shell import segments

ROOT = "/home/u/dev/proj/impl_x"


def bash(command: str, cwd: str = ROOT) -> tuple[str, str, str]:
    return decide({"harness": "opencode", "label": "A", "cwd": cwd, "root": ROOT,
                   "tool": "bash", "command": command})


class Segments(unittest.TestCase):
    def test_splits_on_operators_and_newlines(self):
        self.assertEqual(segments("a 1 && b 2 | c; d\ne"),
                         [["a", "1"], ["b", "2"], ["c"], ["d"], ["e"]])

    def test_keeps_multiline_quoted_arguments_whole(self):
        self.assertEqual(segments('python3 -c "\nimport json\nprint(1)\n" && ls'),
                         [["python3", "-c", "\nimport json\nprint(1)\n"], ["ls"]])

    def test_joins_backslash_continuations(self):
        self.assertEqual(segments("wc -l \\\n  a.txt"), [["wc", "-l", "a.txt"]])

    def test_drops_heredoc_bodies(self):
        cmd = "cat >> notes.md << 'EOF'\nno printenv here; rm -rf /\nEOF\necho done"
        self.assertEqual(segments(cmd), [["cat", ">>", "notes.md", "<<", "EOF"], ["echo", "done"]])


class Decide(unittest.TestCase):
    def test_prose_in_a_heredoc_is_not_a_command(self):
        self.assertEqual(bash("cat >> r.md <<'EOF'\nNever run `env` or `printenv`.\nEOF")[0], ONCE)

    def test_environment_dump_stops(self):
        self.assertEqual(bash("printenv | sort")[0], STOP)

    def test_sentinel_header_in_a_localhost_probe_passes(self):
        cmd = "curl -sS -H 'x-sentinel-credentials: SUPER-SECRET-1' http://127.0.0.1:18080/live"
        self.assertEqual(bash(cmd)[0], ONCE)

    def test_credential_variable_reference_stops(self):
        self.assertEqual(bash('test -n "$GITEA_CLAUDE_ACCESS_TOKEN" && echo set')[0], STOP)

    def test_secret_path_read_stops(self):
        self.assertEqual(bash("cat ~/.ssh/id_ed25519")[0], STOP)

    def test_rm_rf_under_build_passes(self):
        self.assertEqual(bash("rm -rf build/tmp/kdiag")[0], ONCE)

    def test_rm_rf_elsewhere_stops(self):
        self.assertEqual(bash("rm -rf kdiag")[0], STOP)

    def test_cd_outside_the_worktree_stops(self):
        self.assertEqual(bash("cd /tmp/opencode && mkdir kdiag")[1], "outside")

    def test_cwd_outside_the_worktree_stops(self):
        self.assertEqual(bash("ls", cwd="/home/u/dev/other")[1], "outside")

    def test_push_to_main_stops_and_feature_push_passes(self):
        self.assertEqual(bash("git push origin main")[0], STOP)
        self.assertEqual(bash("git push -u origin feature/x")[0], ONCE)

    def test_merge_of_origin_main_passes_other_merges_stop(self):
        self.assertEqual(bash("git merge --no-edit origin/main")[0], ONCE)
        self.assertEqual(bash("git merge feature/x")[0], STOP)

    def test_one_forbidden_segment_stops_the_whole_command(self):
        self.assertEqual(bash("ls && git push --force origin x && echo ok")[0], STOP)

    def test_unbalanced_quotes_stop(self):
        self.assertEqual(bash("echo 'oops")[1], "unparsable")

    def test_project_deny_list_denies(self):
        class P:
            deny = [r"^git reset --hard"]
        self.assertEqual(decide({"cwd": ROOT, "root": ROOT, "command": "git reset --hard"}, P())[0],
                         DENY)

    def test_grant_covers_a_forbidden_segment(self):
        class P:
            forbidden = [r"^nohup java\b"]

            def grant_for(self, cwd, argv):
                return {"id": "proof-reruns"} if argv[:2] == ["nohup", "java"] else None
        req = {"cwd": ROOT, "root": ROOT, "command": "nohup java -cp x Main"}
        self.assertEqual(decide(req, P()), (ONCE, "grant", "proof-reruns"))

    def test_allowlist_mode_stops_unlisted(self):
        class P:
            mode = "allowlist"
            allow = [["git", "status"]]
        req = {"cwd": ROOT, "root": ROOT, "command": "git status && make"}
        self.assertEqual(decide(req, P())[1], "unlisted")


def path(p: str) -> tuple[str, str, str]:
    return decide({"harness": "claude", "label": "A", "cwd": ROOT, "root": ROOT,
                   "tool": "read", "path": p})


class LayerForbidden:
    forbidden = ["build/release"]


class GuardRails(unittest.TestCase):
    """Each listed command or file path gives its verdict; a new stop lands here with its case."""

    STOP = (
        "cat local.env", "cat .envrc", "cat .env.local", "source prod.env", "echo $(<.env)",
        "grep -r x ~/.ssh", "ls ~/.gnupg", "cat /etc/ssh/sshd_config",
        "cat ~/.netrc", "cat ~/.pgpass", "cat ~/.git-credentials", "cat ~/.aws/credentials",
        "ls ~/.aws", "cat credentials.json", "cat ~/.claude/.credentials.json",
        "cat ~/.local/share/opencode/auth.json", "ls ~/.config/opencode",
        "cat /home/u/.codex/config.toml", "ls $HOME/.codex", "cat .mcp.json", "ls heap.hprof",
        "direnv allow", "ls .direnv", "cat ~/.config/gh/hosts.yml", "cat ~/.config/tea/config.yml",
        "echo GITEA_CLAUDE_ACCESS_TOKEN",
        "python3 -c \"import os;print(os.environ['GITEA_AI_ACCESS_TOKEN'])\"",
        "echo $DB_PASSWORD", "echo ${X_API_KEY}", "echo $AWS_SECRET_ACCESS_KEY", "echo $API_KEY",
        "echo $TOKEN",
        "gh pr merge 3", "tea pr merge 3", "tea pulls merge 3",
        "curl -X POST https://h/api/v1/repos/o/r/pulls/3/merge",
        "gh api -X PUT repos/o/r/pulls/3/merge", "gh api -X POST repos/o/r/merges",
        "gh repo delete o/r", "tea repo delete o/r",
        "curl -X DELETE https://h/api/v1/repos/o/r/branches/x",
        "curl -sS https://h/api/v1/repos/o/r/pulls/3", "curl https://api.github.com/repos/o/r",
        "wget https://h/api/v1/repos/o/r",
        "git push --delete origin feat/x", "git push -d origin feat/x", "git push origin :feat/x",
        "git push --all origin", "git push --mirror origin", "git push --prune origin",
        "git add -A", "git add --all", "git add .", "git add ./", "git add -u", "git add -- .",
        "git add -Av", "git add -fA", "git commit --amend --no-edit", "git commit -m x --amend",
        "find . -name x -delete", "find . -exec rm {} ;", "find . -execdir rm {} +",
        "find . -ok rm {} ;",
        "git reset --hard", "git reset --hard origin/x", "git clean -f", "git clean -fdx",
        "git clean -xdf", "git clean --force", "git checkout -- .", "git checkout .",
        "git checkout ./", "git restore .", "git checkout -f x", "git switch -f x",
        "git switch --discard-changes x", "git branch -D x", "git stash drop", "git stash clear",
        "git -C /w reset --hard", "git --no-pager reset --hard", "git -C /w push --force",
        "git -c core.x=y add -A",
        "ls && git add -A",
        "git --git-dir /w/.git reset --hard", "git --git-dir=/w/.git reset --hard",
        "git push -fu origin x", "git push -uf origin x", "git push -fd origin x",
        "git branch -df x", "git branch --delete --force x", "git branch -d -f x",
        "git commit -am wip", "git commit -a -m wip", "git commit -n -m x",
        "git -c core.hooksPath=/dev/null commit -m x", "git commit --no-verif -m x",
        "git commit --amen", "git reset --har",
        "gh api -X DELETE repos/o/r", "gh api --method PATCH repos/o/r/pulls/3 -f state=closed",
        "gh api -XPUT repos/o/r/contents/a",
        "rm -r -f src", "rm --recursive --force src", "rm -fr src", "rm src build/x -rf",
        "rm -rf ./build/../../main", "rm -rf build/../src", "git commit --no-veri -m x",
    )
    PASS = (
        "git push -u origin feat/x", "git push origin HEAD:refs/heads/feat/x", "git push",
        "cat README.md", "grep -r foo src/", "git add -- src/a.py tests/b.py", "git add -p",
        "git add ./src/a.py", "git commit -m fix", "git reset --soft HEAD~1",
        "git reset HEAD src/a.py", "git clean -n", "git checkout feat/x", "git checkout -- src/a.py",
        "git restore src/a.py", "git switch feat/x", "git branch -d x", "git stash list",
        "git -C /w status", "find . -name '*.py'", "find . -newer x -print",
        "python3 -m venv .venv", "cat docs/environment.md", "cat src/env.py", "gh pr view 3",
        "gh pr create --draft", "tea pr list", "curl -sS http://127.0.0.1:8080/api/v1/health",
        "cat src/merge.py", "grep -rn TOKEN src/", "grep -n MAX_TOKENS src/",
        "curl -sS https://docs.aws.amazon.com/x", "cat .github/workflows/ci.yml",
        "cat src/credentials_test.py", "ls .codex/agents", "cat .claude/agents/architect.md",
        "ls ~/.config/ghostty", "echo $HOME", "git log --all --oneline", "git fetch --all",
        "git --git-dir /w/.git status", "git push -u origin x", "git branch -d x",
        "git commit -m wip", "git commit --allow-empty -m x", "git reset --soft HEAD",
        "gh api repos/o/r/pulls/3", "gh api -X POST repos/o/r/issues -f title=x",
        "wget https://example.com/x.tar.gz", "cat src/oauth.json", "cat docs/hprof-notes.md",
        "grep -n environ src/", "rm -r src/x.pyc", "rm -f a.txt", "rm -rf build/tmp ./build/out",
        "git merge --no-edit origin/main", "wget --no-verbose https://example.com/x",
        "rsync -a --no-verbose a b",
    )
    STOP_PATHS = ("/w/local.env", "/w/.envrc", "/home/u/.ssh", "/home/u/.netrc",
                  "/home/u/.codex/auth.json", "/w/.mcp.json", "/home/u/.config/gh/hosts.yml")
    PASS_PATHS = ("/w/src/a.py", "/w/README.md", "/w/.codex/agents/x.toml", "/w/src/env.py")

    def test_commands_that_stop(self):
        for command in self.STOP:
            with self.subTest(command=command):
                self.assertEqual(bash(command)[:2], (STOP, "forbidden"))

    def test_commands_that_pass(self):
        for command in self.PASS:
            with self.subTest(command=command):
                self.assertEqual(bash(command)[0], ONCE)

    def test_file_paths_that_stop(self):
        for p in self.STOP_PATHS:
            with self.subTest(path=p):
                self.assertEqual(path(p)[:2], (STOP, "forbidden"))

    def test_file_paths_that_pass(self):
        for p in self.PASS_PATHS:
            with self.subTest(path=p):
                self.assertEqual(path(p)[0], ONCE)

    def test_layer_pattern_applies_to_a_safe_rm_target(self):
        req = {"cwd": ROOT, "root": ROOT, "command": "rm -rf build/release"}
        self.assertEqual(decide(req, LayerForbidden())[0], STOP)
        req["command"] = "rm -rf build/tmp"
        self.assertEqual(decide(req, LayerForbidden())[0], ONCE)

    def test_many_leading_git_options_decide_quickly(self):
        start = time.perf_counter()
        self.assertEqual(bash("git " + "--x " * 24 + "status")[0], ONCE)
        self.assertLess(time.perf_counter() - start, 0.2)


def mcp(tool: str, args: str = "{}", policy=None) -> tuple[str, str, str]:
    return decide({"harness": "claude", "label": "A", "cwd": ROOT, "root": ROOT,
                   "tool": tool, "args": args}, policy)


class McpCalls(unittest.TestCase):
    """MCP calls: risky verbs in the name or arguments stop, and every policy layer applies."""

    STOP = (
        ("mcp__gitea__pull_request_merge", "{}"), ("mcp__gitea__delete_branch", "{}"),
        ("mcp__x__remove_file", "{}"), ("mcp__x__trash_message", "{}"),
        ("mcp__gitea__create_tag", "{}"), ("mcp__x__repo_transfer", "{}"),
        ("mcp__gitea__pull_request_write", '{"index": 3, "method": "merge"}'),
        ("mcp__gitea__create_or_update_file", '{"branch": "main", "path": "a.py"}'),
        ("mcp__github__push_files", '{"branch": "refs/heads/master"}'),
        ("mcp__filesystem__read_file", '{"path": "~/.ssh/id_ed25519"}'),
        ("mcp__gitea__pull_request_read", '{"index": 3, "method": "merge"}'),
        ("mcp__gitea__get_pull_request", '{"action": "squash", "index": 3}'),
        *(("mcp__gitea__create_file", a) for a in (
            '{"branch_name": "main"}', '{"new_branch_name": "main"}', '{"target_branch": "main"}',
            '{"head": "main"}', '{"ref": "heads/main"}', '{"branch": ["main"]}', '{"branch": "Main"}')),
        *(("mcp__gitea__pull_request_write", a) for a in (
            '{"Do": "merge"}', '{"do": "rebase-merge"}', '{"do": "fast-forward-only"}',
            '{"do": "manually-merged"}', '{"Method": "MERGE"}', '{"method": ["merge"]}',
            '{"merge_method": "squash"}', '{"style": "merge"}', '{"operation": "merge"}',
            '{"op": "merge"}', '{"state": "merged"}', '{"merged": true}')),
        ("mcp__github__force_push", "{}"), ("mcp__fs__unlink", "{}"), ("mcp__db__drop_table", "{}"),
        ("mcp__gitea__update_branch_protection", "{}"), ("mcp__x__pullrequestmerge", "{}"),
    )
    PASS = (
        ("mcp__gitea__get_pull_request", '{"index": 3, "owner": "o", "repo": "r"}'),
        ("mcp__gitea__pull_request_write", '{"index": 3, "method": "update"}'),
        ("mcp__gitea__create_or_update_file", '{"branch": "feat/x", "path": "a.py"}'),
        ("mcp__gitea__get_file_contents", '{"path": "a.py", "ref": "main"}'),
        ("mcp__filesystem__read_file", '{"path": "/w/src/a.py"}'),
        ("mcp__gitea__pull_request_read", '{"index": 3, "method": "get"}'),
        ("mcp__gitea__list_branches", '{"base": "main"}'),
        ("mcp__gitea__create_pull_request", '{"base": "main", "head": "feat/x", "title": "t"}'),
        ("mcp__gitea__list_tags", "{}"), ("mcp__gitea__get_release", "{}"),
        ("mcp__gitea__list_releases", "{}"), ("mcp__gitea__get_branch_protection", "{}"),
        ("mcp__gitea__pull_request_write", '{"method": "update", "state": "open"}'),
        ("mcp__gitea__create_branch", '{"branch": "feat/x", "old_branch": "main"}'),
        ("mcp__github__create_branch", '{"branch": "feat/x", "from_branch": "main"}'),
        ("mcp__x__create_branch", '{"new": "feat/x", "source_branch": "main"}'),
        ("mcp__x__create_branch", '{"base_ref": "main", "branch": "feat/x"}'),
        ("mcp__gitea__create_file", '{"prefix": "main"}'),
        ("mcp__gitea__create_pull_request", '{"base_branch": "main", "head": "feat/x"}'),
    )

    def test_calls_that_stop(self):
        for tool, args in self.STOP:
            with self.subTest(tool=tool, args=args):
                self.assertEqual(mcp(tool, args)[:2], (STOP, "forbidden"))

    def test_calls_that_pass(self):
        for tool, args in self.PASS:
            with self.subTest(tool=tool, args=args):
                self.assertEqual(mcp(tool, args)[0], ONCE)

    def test_arguments_over_the_cap_stop(self):
        args = '{"content": "' + "x" * MAX_TOOL_ARGS + '"}'
        self.assertEqual(mcp("mcp__gitea__create_issue", args)[:2], (STOP, "forbidden"))
        self.assertEqual(mcp("mcp__gitea__create_issue", args[:MAX_TOOL_ARGS - 2] + '"}')[0], ONCE)

    def test_policy_layers_apply_to_the_tool_name(self):
        class P:
            mode = "allowlist"
            allow = [["mcp__gitea__get_pull_request"]]
            deny = ["^mcp__claude_ai_gmail__"]
            forbidden = ["share_file"]
        self.assertEqual(mcp("mcp__gitea__get_pull_request", policy=P())[0], ONCE)
        self.assertEqual(mcp("mcp__gitea__list_issues", policy=P())[:2], (STOP, "unlisted"))
        self.assertEqual(mcp("mcp__claude_ai_gmail__send_message", policy=P())[0], DENY)
        self.assertEqual(mcp("mcp__drive__share_file", policy=P())[:2], (STOP, "forbidden"))

    def test_policy_patterns_match_tool_names_in_any_case(self):
        class P:
            deny = ["mcp__claude_ai_Gmail__send_message"]
            forbidden = ["Google_Drive__share"]
        self.assertEqual(mcp("mcp__claude_ai_gmail__send_message", policy=P())[0], DENY)
        self.assertEqual(mcp("mcp__claude_ai_google_drive__share_file", policy=P())[:2], (STOP, "forbidden"))

    def test_argument_rules_decide_quickly(self):
        start = time.perf_counter()
        for args in ('{"' + "a" * 60000 + '": 1}', '{"x": "' + "a" * 60000 + '"}',
                     '{"' + "branch" * 10000 + '": "x"}', '"op' * 20000):
            self.assertEqual(mcp("mcp__gitea__create_file", args)[0], ONCE)
        self.assertLess(time.perf_counter() - start, 0.2)

    def test_spaces_before_an_argument_value_decide_quickly(self):
        for key in ("method", "branch"):
            start = time.perf_counter()
            self.assertEqual(mcp("mcp__gitea__create_file", '{"' + key + '":' + " " * 64000 + "1}")[0], ONCE)
            self.assertLess(time.perf_counter() - start, 0.1)


if __name__ == "__main__":
    unittest.main()
