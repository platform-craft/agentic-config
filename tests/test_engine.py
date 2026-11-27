"""Engine decisions for the cases that produced wrong stops or near misses in real runs."""

import unittest

from agentic_watchdog.engine import DENY, ONCE, STOP, decide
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


if __name__ == "__main__":
    unittest.main()
