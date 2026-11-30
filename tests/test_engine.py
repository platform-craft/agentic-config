"""Engine decisions for the cases that produced wrong stops or near misses in real runs."""

import os
import tempfile
import time
import unittest

from agentic_director.engine import (DENY, MAX_TOOL_ARGS, ONCE, OUTSIDE_WRITE_HINT, REJECT, STOP, UNRESOLVED_WRITE_HINT,
                                     decide)
from agentic_director.shell import segments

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


class LineContinuation(unittest.TestCase):
    def test_continuation_inside_a_word_is_unparsable(self):
        for cmd in ("git push --for\\\nce origin x", "git push -\\\nf origin x",
                    "git pu\\\nsh --force origin x", "git push origin ma\\\nin"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "unparsable"), cmd)

    def test_escaped_backslash_before_newline_is_stopped(self):
        self.assertEqual(bash("echo \\\\\ngit push --force origin x")[:2], (STOP, "forbidden"))

    def test_comment_after_a_continuation_does_not_hide_the_next_line(self):
        for cmd in ("echo x \\\n# it's\ngit push --force origin main # '",
                    'echo x \\\n# say "hi\ngit push --force origin main # "'):
            self.assertEqual(bash(cmd)[:2], (STOP, "forbidden"), cmd)

    def test_continuation_after_a_blank_or_operator_parses(self):
        self.assertEqual(segments("cp a b \\\n  build/"), [["cp", "a", "b", "build/"]])
        self.assertEqual(segments("cp a b\t\\\n  build/"), [["cp", "a", "b", "build/"]])
        for op in ("&&", ";", "|"):
            self.assertEqual(segments(f"a {op}\\\nb"), [["a"], ["b"]], op)


class HereDocuments(unittest.TestCase):
    def test_quoted_operator_does_not_hide_the_next_line(self):
        self.assertEqual(bash("echo '<<X'\ngit push --force origin main")[0], STOP)

    def test_here_string_is_not_a_here_document(self):
        self.assertEqual(segments("cat <<<x\nls"), [["cat", "<<<x"], ["ls"]])
        self.assertEqual(bash("cat <<<x\ngit push --force origin main")[0], STOP)

    def test_unterminated_here_document_goes_to_the_human(self):
        self.assertEqual(bash("cat <<EOF\nls -la")[1], "unparsable")

    def test_dash_form_strips_the_body(self):
        self.assertEqual(segments("cat <<-EOF\n\trm -rf /\nEOF\nls"), [["cat", "<<-EOF"], ["ls"]])


PUSH = "git push --force origin main"


class HereDocumentEvasions(unittest.TestCase):
    def assertStops(self, command: str):
        self.assertIn(bash(command)[0], (STOP, REJECT), repr(command))

    def test_terminator_must_match_the_whole_line(self):
        for near in (" EOF", "\tEOF", "EOF ", "EOF\r"):
            self.assertStops(f"cat <<EOF\n{near}\ncat <<Z\nEOF\n{PUSH}\nZ\n")
        self.assertStops(f"cat <<-EOF\n  EOF\ncat <<Z\nEOF\n{PUSH}\nZ\n")

    def test_delimiter_is_the_whole_word(self):
        self.assertStops(f"cat <<E\"OF\"\nx\nEOF\n{PUSH}\nE\n")
        self.assertStops(f"cat <<'EOF'x\nEOFx\n{PUSH}\nEOF\n")
        self.assertStops(f"cat <<a-b\nx\na-b\n{PUSH}\na\n")
        self.assertStops(f"cat <<EOF.txt\nEOF.txt\n{PUSH}\nEOF\n")

    def test_unrecognized_delimiter_body_is_not_parsed_as_shell(self):
        self.assertStops(f"cat <<\\EOF\nit's\nEOF\n{PUSH}\necho \\'")
        self.assertStops(f"cat <<1\nit's\n1\n{PUSH}\necho \\'")

    def test_arithmetic_shift_is_not_a_here_document(self):
        self.assertStops(f"echo $((1<<X))\n{PUSH}\nX\n")
        self.assertStops(f"(( a = 1<<EOF ))\n{PUSH}\nEOF\n")

    def test_comment_does_not_join_the_next_line(self):
        for line in ("echo hi #c", "echo a#b", "echo ${#x}", "echo $#"):
            self.assertStops(f"{line}\n{PUSH}")

    def test_ansi_c_quote_does_not_hide_a_line(self):
        self.assertStops(f"echo $'\\''\n{PUSH}\necho \\'")


class HereDocumentBodyBackstop(unittest.TestCase):
    def test_continued_or_unreadable_body_lines_still_stop(self):
        for body in ("git push \\\n--force origin x", "git push --for\\\nce origin x", "git push origin \\\nmain",
                     "rm -r \\\n-f /", "git push $'--force' origin x", "echo 'a\n'; git push --force origin x"):
            shell = "sh" if "origin \\\nmain" in body else "bash"
            verdict = bash(f"{shell} <<'EOF'\n{body}\nEOF")
            self.assertEqual(verdict[:2], (STOP, "forbidden"), repr(body))

    def test_security_review_forms_stop(self):
        for cmd in ("bash <<'EOF'\n# note \\\ngit push --force origin x\nEOF",
                    "cat <<'A' && bash <<'B'\necho '\nA\ngit push --force origin x\n# '\nB",
                    "bash <<'EOF'\nbash <<'X'\ngit push --force origin x\nX\nEOF",
                    "cat <<'A' && bash <<'B'\nhello\nA\ngit push --force origin x\nB",
                    "bash <<'EOF'\necho don't; git push --force origin x\nEOF"):
            self.assertEqual(bash(cmd)[:2], (STOP, "forbidden"), repr(cmd))

    def test_deny_pattern_matches_across_a_newline_in_an_argument(self):
        class P:
            deny = [r"^git reset .*--hard"]
        verdict = decide({"cwd": ROOT, "root": ROOT, "command": "git reset 'a\n' --hard"}, P())
        self.assertEqual(verdict[0], DENY)

    def test_apostrophe_message_is_still_accepted(self):
        self.assertEqual(bash("git commit -F - <<'EOF'\ndon't panic\nEOF")[0], ONCE)

    def test_harmless_bodies_are_still_accepted(self):
        self.assertEqual(bash("cat <<'EOF'\nhello \\\nworld\nEOF")[0], ONCE)
        self.assertEqual(bash("python3 <<'EOF'\nprint(1)\nEOF")[0], ONCE)


class NewlineInArgument(unittest.TestCase):
    def test_newline_in_a_quoted_argument_does_not_hide_a_flag(self):
        for cmd in ("git push 'a\n' --force origin x", "git push 'a\n--force' origin x"):
            self.assertEqual(bash(cmd)[:2], (STOP, "forbidden"), repr(cmd))

    def test_multiline_commit_message_is_accepted(self):
        self.assertEqual(bash("git commit -m 'a\nb'")[0], ONCE)


class SecurityRegressions(unittest.TestCase):
    def test_hidden_command_strings_stop(self):
        for cmd in (f"cat <<\"E\"OF\nx\nEOF\n{PUSH}\nE",
                    f"cat <<END-OF\nx\nEND-OF\n{PUSH}\nEND",
                    f"cat <<\\EOF\n'\nEOF\n{PUSH}\n'",
                    f"cat <<EOF\n EOF\ncat <<Y\nEOF\n{PUSH}\nY",
                    f"echo $'\\' <<X #'\n{PUSH}\nX",
                    f"echo \"$(echo '\" <<X \"')\"\n{PUSH}\nX",
                    f"echo $((1<<X))\n{PUSH}\nX",
                    f"(true)#x <<X\n{PUSH}\nX",
                    f"cat <<X \\\n; {PUSH}\nX"):
            with self.subTest(cmd=cmd):
                self.assertIn(bash(cmd)[0], (STOP, REJECT))

    def test_forbidden_line_in_a_body_goes_to_the_human(self):
        self.assertEqual(bash(f"cat <<EOF\n{PUSH}\nEOF")[0], STOP)

    def test_many_here_documents_scan_in_linear_time(self):
        start = time.monotonic()
        bash("cat <<A\nA\n" * 100000)
        self.assertLess(time.monotonic() - start, 5)

    def test_nul_in_a_path_stops(self):
        r = decide({"harness": "opencode", "label": "A", "cwd": ROOT, "root": ROOT,
                    "tool": "write", "path": "a\x00b"})
        self.assertEqual(r[1], "outside")

    def test_write_with_no_root_stops(self):
        for root in (None, ""):
            r = decide({"harness": "opencode", "label": "A", "cwd": "/etc", "root": root,
                        "tool": "write", "path": "/etc/x"})
            self.assertEqual(r[:2], (STOP, "outside"))


class RecheckEvasions(unittest.TestCase):
    def assertStops(self, command: str):
        self.assertIn(bash(command)[0], (STOP, REJECT), repr(command))

    def test_here_document_in_a_quoted_substitution_keeps_quote_state(self):
        self.assertStops(f"git commit -m \"$(cat <<'EOF'\nit\"s\nEOF\n)\"\n{PUSH}\necho \"")
        self.assertStops(f"echo \"`cat <<EOF\n\"\nEOF\n`\"\n{PUSH}\necho \"")
        self.assertStops(f"echo \"$(echo \")\"\n{PUSH}\necho \"x\")\"")

    def test_hash_after_an_escape_or_substitution_is_not_a_comment(self):
        self.assertStops(f"echo \\ #; {PUSH}")
        self.assertStops(f"echo \\\t#; {PUSH}")
        self.assertStops(f"echo $(echo)#; {PUSH}")
        self.assertStops(f"echo $(true)#; {PUSH}")
        self.assertStops(f"x=$(pwd)#;{PUSH}")
        self.assertStops(f"cat <<EOF\nok\nEOF\necho $(true)#; {PUSH}")
        self.assertStops(f"echo \\&#; {PUSH}")
        self.assertStops(f"echo <(true)#; {PUSH}")

    def test_comments_still_end_at_the_line(self):
        self.assertStops(f"(true)#x <<X\n{PUSH}\nX")
        self.assertStops(f"echo hi #c\n{PUSH}")
        self.assertEqual(bash("echo hi #; git push --force origin main")[0], ONCE)

    def test_routine_commit_message_still_passes(self):
        self.assertEqual(bash("git commit -m \"$(cat <<'EOF'\nfix: x\n\nbody (#41)\nEOF\n)\"")[0], ONCE)

    def test_earlier_substitution_does_not_block_a_later_here_document(self):
        self.assertEqual(bash("echo $(date)\ncat > n.md <<EOF\nhi\nEOF")[0], ONCE)


class RecheckTwoEvasions(unittest.TestCase):
    def assertStops(self, command: str):
        self.assertIn(bash(command)[0], (STOP, REJECT), repr(command))

    def test_case_pattern_paren_does_not_close_the_substitution(self):
        self.assertStops(f"x=$(case a in a) echo;; esac)#; {PUSH}")
        self.assertStops(f"x=$(case a in a) echo;; esac)#x\n{PUSH}")
        self.assertStops(f"echo \"$(case a in a) echo '\"' ;; esac)\"\n{PUSH}\necho \\'")

    def test_hash_inside_a_parameter_expansion_or_backticks_is_not_a_comment(self):
        self.assertStops(f"echo ${{x:- #}}; {PUSH}")
        self.assertStops(f"echo ${{x:-)#}}; {PUSH}")
        self.assertStops(f"echo `echo #`; {PUSH}\n`")

    def test_backticks_follow_their_own_rules(self):
        self.assertStops(f"echo `cat <<EOF\n`\n{PUSH} \"$(\n)\"\nEOF\n`")
        self.assertStops(f"echo `echo \\\\'`\n{PUSH}\necho \\'")

    def test_unquoted_here_document_body_runs_substitutions(self):
        self.assertStops(f"cat <<EOF\n$({PUSH} \"$(\n)\")\nEOF")
        self.assertStops(f"cat <<EOF\n`{PUSH}`\nEOF")

    def test_continued_line_in_an_unquoted_body_cannot_split_a_substitution(self):
        for cmd in (f"cat <<EOF\n$\\\n({PUSH})\nEOF",
                    f"cat <<EOF\nx $\\\n({PUSH}) y\nEOF",
                    f"cat <<EOF\n${{x:-$\\\n({PUSH})}}\nEOF",
                    f"git commit -m \"$(cat <<EOF\nmsg $\\\n({PUSH})\nEOF\n)\"",
                    f"cat <<EOF\nx\\\nEOF\ncat <<'Y'\nEOF\n{PUSH} \"$(\n)\"\nY"):
            self.assertIn(bash(cmd)[0], (STOP, REJECT), repr(cmd))

    def test_routine_here_document_commands_still_pass(self):
        self.assertEqual(bash("git commit -m \"$(cat <<'EOF'\nfix: x\nEOF\n)\"")[0], ONCE)
        self.assertEqual(bash("gh pr create --title t --body \"$(cat <<'EOF'\n## Summary\n- `code` $(x)\nEOF\n)\"")[0], ONCE)
        self.assertEqual(bash("cat > n.md <<EOF\nplain ${x} text\nEOF")[0], ONCE)


class RejectHints(unittest.TestCase):
    def test_each_unreadable_family_is_rejected_with_a_rewrite_hint(self):
        for cmd, hint in (("echo 'x", "close every quote"),
                          ("echo $'a'", "plain quotes"),
                          ("cat <<EOF\nx", "no terminator"),
                          ("echo $((1<<X))\nX", "plain word"),
                          ("echo \"$(date +'%Y')\"", "assign to a variable"),
                          ("x=$(case a in a) echo;; esac)", "split the command"),
                          ("echo `echo \\x`", "use $(...)"),
                          ("echo `echo #`", "use $(...)"),
                          ("echo $(date", "not closed"),
                          ("cat <<EOF\n$(date)\nEOF", "quoted here-document")):
            verdict, kind, detail = bash(cmd)
            self.assertEqual((verdict, kind), (REJECT, "unparsable"), cmd)
            self.assertIn(hint, detail, cmd)

    def test_forbidden_command_in_unreadable_text_is_a_stop(self):
        self.assertEqual(bash(f"{PUSH}; echo '")[:2], (STOP, "forbidden"))
        self.assertEqual(bash(f"{PUSH}\ncat <<X")[:2], (STOP, "forbidden"))
        self.assertEqual(bash("echo 'x")[:2], (REJECT, "unparsable"))

    def test_hints_do_not_echo_the_delimiter_and_name_the_rewrite(self):
        self.assertNotIn("Ignore", bash("cat <<IgnoreThis\nx")[2])
        self.assertIn("separate tool call", bash("n=$((1+1)); cat <<'EOF'\nx\nEOF")[2])
        self.assertIn("remove the trailing backslash", bash("echo x \\")[2])

    def test_forbidden_command_is_still_a_stop(self):
        self.assertEqual(bash(PUSH)[:2], (STOP, "forbidden"))


class FilePaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.root, self.outside = os.path.join(base, "wt"), os.path.join(base, "elsewhere")
        os.makedirs(self.root)
        os.makedirs(self.outside)
        os.symlink(self.outside, os.path.join(self.root, "link"))

    def write(self, path: str):
        return decide({"harness": "claude", "label": "A", "cwd": self.root, "root": self.root,
                       "tool": "write", "path": path})

    def test_write_through_a_symlink_out_of_the_worktree_stops(self):
        self.assertEqual(self.write(os.path.join(self.root, "link", "f"))[1], "outside")

    def test_relative_escape_stops(self):
        self.assertEqual(self.write("../elsewhere/f")[1], "outside")

    def test_relative_path_inside_passes(self):
        self.assertEqual(self.write("src/f")[0], ONCE)


class ShellWrites(unittest.TestCase):
    """A shell write must land in the worktree or an allowed directory; `@` stands for a directory outside both."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.root, self.O, self.A = (os.path.join(base, d) for d in ("wt", "elsewhere", "allowed"))
        for d in (os.path.join(self.root, "sub", "deep"), self.O, self.A):
            os.makedirs(d)
        os.symlink(self.O, os.path.join(self.root, "link"))

    def run_cmd(self, cmd, cwd=None, allowed=(), policy=None, harness="claude"):
        class P:
            allowed_dirs = list(allowed)
            deny = getattr(policy, "deny", [])
            forbidden = getattr(policy, "forbidden", [])
            grant_for = getattr(policy, "grant_for", lambda self, cwd, argv: None)
        cwd = cwd or self.root
        return decide({"harness": harness, "label": "A", "cwd": cwd, "root": self.root, "tool": "bash",
                       "command": cmd.replace("@", self.O)}, P())

    def check(self, cmds, expected, **kw):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_cmd(cmd, **kw)[0], expected)

    def outside(self, cmds, **kw):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_cmd(cmd, **kw)[:3], (REJECT, "rejected", OUTSIDE_WRITE_HINT))

    def unresolved(self, cmds, **kw):
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_cmd(cmd, **kw)[:3], (REJECT, "rejected", UNRESOLVED_WRITE_HINT))

    def test_each_writer_form_outside_is_rejected(self):
        self.outside(["echo x > @/f", "echo x >>@/f", "echo x 2> @/f", "echo x &> @/f", "echo x >| @/f",
                      "echo x >&@/f", "echo x 3>@/f", "exec 3>@/f", "echo x | tee -a @/f", "truncate -s 0 @/f",
                      "cp a @/f", "mv a @/", "install -m 644 a @/f", "cp -t @ a", "cp --target-directory=@ a",
                      "cp a @/f 2>/dev/null", "cp a @/f 2> err.log", "ln -s a @/l", "ln ~/.bashrc x",
                      "ln -s /usr/bin/python3 py", "ln -s ~ h", "dd if=a of=@/f", "sed -i s/a/b/ @/f",
                      "sed -i '/x/d' @/f", "sed -i -e s/a/b/ @/f", "perl -pi -e 's/a/b/' @/f",
                      "touch @/f", "mkdir -p @/d", "rm -f @/f", "rmdir @/d", "echo x > ~/.bashrc",
                      "tee ~/.claude/settings.json", "echo x > ../elsewhere/f", "cp f /elsewhere/agentic_director/__init__.py",
                      "echo hi>@/f", "echo hi>>@/f", "ls>@/f", "echo hi>~/.bashrc", "cp --target-directory @ a",
                      "mv a @/x -S bak", "install a @/x -m 644", "ln -s a @/l -f", "install -- a -m @/x",
                      'echo x"">@/f', "echo ''hi>@/f''", 'echo ""hi>@/f""', "echo 'hi>@/f'; echo h\\i>@/f", "echo done>&@/f",
                      "echo hi>|@/f", "echo y # 'a'\necho h\\i>@/f", 'echo hi >"@/f"', "echo 3<>@/f",
                      "exec {fd}>@/f", "bash -c \"echo ''hi>@/f''\""])

    def test_writes_inside_allowed_and_to_dev_pass(self):
        os.makedirs(os.path.join(self.root, "build"))
        self.check(["echo x > f", "echo x >> sub/f", "tee f", "cp /etc/hosts sub/x", "ln -s a b", "ln a b",
                    "sed -i '/^x/d' f", "perl -pi -e 's/a/b/' f", "mkdir -p build/x", "rm -f a.txt",
                    "dd if=/dev/zero of=f", "ls 2>/dev/null", "echo x >/dev/stdout", "echo x >/dev/stderr",
                    "echo x >/dev/fd/3", "echo x >/dev/tty", "ls &>/dev/null", "x=$(git rev-parse HEAD 2>/dev/null)",
                    "x=`ls 2>/dev/null`", "cat > n.md <<'EOF'\nx\nEOF", "echo '> quote' >> notes.md",
                    "cp *.py sub/", "make 2>&1 | tail", "ln -s ../a sub/b", "ln -s a sub/"], ONCE)
        self.check([f"echo x > {self.A}/f"], ONCE, allowed=[self.A])

    def test_fd_duplication_is_not_a_file(self):
        self.check(["make 2>&1", "cmd >&2", "cmd 2>&-", "make 2>&1 | tee build.log", "cd sub && x=$(cmd 2>&1)",
                    "cd - && x=$(cmd 2>&1)"], ONCE)

    def test_quoted_text_with_a_greater_than_is_not_a_redirect(self):
        self.check(["echo 'a>b'", 'echo "x>$HOME"', 'git commit -m "fix a->b"', "echo 'a>b' > f", "cp -t sub a",
                    "mv a sub/x -S bak", "install a sub/x -m 644", "echo hi>f", "echo hi>&2"], ONCE)
        for cmd in ("echo hi>.git/x", "echo ''hi>.git/x''", "echo x >| .git/x"):
            self.assertEqual(self.run_cmd(cmd)[:2], (REJECT, "rejected"), cmd)

    def test_symlink_escape_is_rejected(self):
        self.outside(["echo x > link/f", "cp a link/", "echo x > link/../x", "cd -P link && echo x > f"])
        self.outside(["ln -s ../elsewhere/x ../h && echo >> ../h"], cwd=os.path.join(self.root, "sub"))
        self.check(["ln -s ../a sub/b"], ONCE)

    def test_unresolvable_targets_are_rejected(self):
        self.unresolved(["echo x > $D/f", 'echo x > "$f"', "echo x > `pwd`/f", "echo x > $(pwd)/f",
                         "tee ~root/x", "tee {@/a,b}", "cd - && echo x > f", 'cd "$D" && echo x > f',
                         "cd l* && echo x > f", "cp -t@ a", "cp -vt@ a", "ln -vst@ a", "cp --target=@ a", "cp --t=@ a",
                         "cp --target @ a", "install a @/x --mo 644", 'x="cd .."; eval "$x"; echo y > f', "cd wt @ && echo x > f", "echo x > =claude", "eval cd .. && echo x > f",
                         "eval 'cd ..'; echo x > f", "bash -c 'cd sub'; echo x > f", "pushd && echo x > f", "pushd -n sub && echo x > f", "popd; echo x > f",
                         "cd a; cd b; cd c; cd d; cd e; cd f; cd g; cd h; cd i; echo x > f"])

    def test_globs_resolve_against_what_they_match(self):
        for d in ("sub/a.o", "link/b"):
            open(os.path.join(self.root, d), "w").close()
        self.check(["rm -f sub/*.o", "rm -f nomatch*"], ONCE)
        self.outside(["rm -f link/*", "rm -f link/nomatch*", "rm -f /*/*/*/nomatch", "rm -f @/*"])

    def test_cd_candidates(self):
        self.check(["cd sub && echo x > f", "cd sub && cd deep && echo x > f"], ONCE)
        self.outside(["cd .. && echo x > f", "cd ../.. && echo x > .bashrc", "(cd .. && echo x > f)",
                      "false && cd sub/deep; echo x > ../../f", "cd sub/deep | true; echo x > ../../f",
                      "(cd sub/deep); echo x > ../../f", "cd sub; cd ..; echo x > f"])

    def test_nested_shells_and_substitutions_reach(self):
        self.outside(["bash -c 'echo x > @/f'", 'sh -c "tee @/f"', "eval echo x \\> @/f", 'echo "$(echo x > @/f)"',
                      "cd .. && bash -c 'echo x > f'", 'cd .. && echo "$(echo x > f)"'])
        self.check(["bash -c 'echo x > f'", "cd sub && bash -c 'echo x > f'"], ONCE)

    def test_grants_deny_and_stops_beside_an_outside_write(self):
        class P:
            forbidden = [r"^nohup java\b", r"^nohup bash\b"]
            deny = [r"^badcmd\b"]

            def grant_for(self, cwd, argv):
                return {"id": "g1"} if argv[:2] in (["nohup", "java"], ["nohup", "bash"]) else None
        self.assertEqual(self.run_cmd("nohup java -cp x Main > @/f", policy=P())[:2], (REJECT, "rejected"))
        self.assertEqual(self.run_cmd("nohup bash -c 'echo x > @/f'", policy=P()), (ONCE, "grant", "g1"))  # known gap
        self.assertEqual(self.run_cmd("echo x > @/f; git push --force origin x")[0], STOP)
        self.assertEqual(self.run_cmd("echo x > @/f; badcmd", policy=P())[0], DENY)

    def test_both_harnesses(self):
        for harness in ("claude", "opencode"):
            self.assertEqual(self.run_cmd("echo x > @/f", harness=harness)[0], REJECT)
            self.assertEqual(self.run_cmd("echo x > f", harness=harness)[0], ONCE)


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


class GitConfigWrites(unittest.TestCase):
    def test_persistent_config_writes_are_rejected_with_a_hint(self):
        for cmd in ("git config user.name x", "git config include.path x",
                    "git config remote.origin.uploadpack x", "git config --add a.b c", "git config --unset a.b",
                    "git config --unset-all a.b", "git config --replace-all a.b c",
                    "git config --rename-section a b", "git config --remove-section a", "git config -e",
                    "git config --edit", "git config set a.b c", "git config unset a.b", "git config edit",
                    "git config rename-section a b", "git config remove-section a",
                    "git config --global core.fsmonitor x", "git config --local a.b c",
                    "git config --worktree a.b c", "git config --system a.b c", "git config -f f a.b c",
                    "git config --file f a.b c", "git -C x config --unset y", "git --no-pager config a.b c"):
            verdict, kind, hint = bash(cmd)
            self.assertEqual((verdict, kind), (REJECT, "rejected"), cmd)
            self.assertIn("git -c key=value", hint, cmd)

    def test_config_reads_pass(self):
        for cmd in ("git config --get a.b", "git config --get-all a.b", "git config --get-regexp a",
                    "git config --list", "git config -l", "git config get a.b", "git config list",
                    "git config user.name", "git -C x config --file f --get a.b"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_one_shot_config_is_unchanged(self):
        self.assertEqual(bash("git -c core.fsmonitor=x status")[0], ONCE)

    def test_remote_changes_are_rejected(self):
        for cmd in ("git remote add o u", "git remote set-url o u", "git remote rename a b"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)
            self.assertIn("remotes is not allowed", bash(cmd)[2])
        for cmd in ("git remote", "git remote -v", "git remote get-url origin"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_shell_writes_into_git_directories_are_rejected(self):
        for cmd in ("echo x >> .git/config", "echo x > .git/info/attributes", "echo x | tee -a .bare/config",
                    "echo x >> wt/config.worktree", "echo gitdir: x > .git", "echo x >> .git"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)
        self.assertEqual(bash("echo x >> notes.md")[0], ONCE)

    def test_file_tool_writes_into_git_directories_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            os.makedirs(f"{root}/.git")
            os.makedirs(f"{root}/bare/objects")
            open(f"{root}/bare/HEAD", "w").close()
            os.makedirs(f"{root}/wtfile")
            os.makedirs(f"{root}/repo.git/objects")
            open(f"{root}/repo.git/HEAD", "w").close()
            open(f"{root}/wtfile/.git", "w").close()
            for path in ("wtfile/.git", "repo.git/info/attributes", ".bare/hooks/x", ".git/config", ".git/hooks/pre-commit", "bare/config", "bare/config.worktree"):
                got = decide({"harness": "claude", "label": "A", "cwd": root, "root": root,
                              "tool": "edit", "path": f"{root}/{path}"})
                self.assertEqual(got, (REJECT, "rejected", "files under .git are not editable"), path)
            for path in ("notes.md", "fixtures.git/HEAD", "docs/x.git"):  # a `*.git` name that is no repository
                got = decide({"harness": "claude", "label": "A", "cwd": root, "root": root,
                              "tool": "write", "path": f"{root}/{path}"})
                self.assertEqual(got[0], ONCE, path)

    def test_forbidden_still_stops_beside_a_reject(self):
        self.assertEqual(bash("git config a.b c && git push --force origin x")[0], STOP)


class WrappedCommands(unittest.TestCase):
    """The program word is found through env words, wrappers, paths and git global options."""

    PUSH = "git push --force origin main"

    def test_forbidden_commands_still_stop_when_disguised(self):
        for cmd in (f"FOO=1 {self.PUSH}", f"/usr/bin/{self.PUSH}", f"command {self.PUSH}", f"exec {self.PUSH}",
                    f"nice -n 5 {self.PUSH}", f"timeout -s KILL 5 {self.PUSH}", f"env -i A=b {self.PUSH}",
                    f"xargs -n 1 {self.PUSH}", f"nohup {self.PUSH}", f"stdbuf -oL {self.PUSH}",
                    f"bash -c '{self.PUSH}'", f"sh -lc \"{self.PUSH}\"", f"eval {self.PUSH}",
                    "git --config-env x=HOME push --force origin main",
                    "git --attr-source HEAD -C d push --force origin main",
                    "bash -c \"bash -c 'bash -c \\\"" + self.PUSH + "\\\"'\""):
            self.assertEqual(bash(cmd)[0], STOP, cmd)

    def test_routine_commands_still_pass(self):
        for cmd in ("git commit -F - <<'EOF'\nfix the thing\nEOF", "gh pr create --body 'a > .git/config'",
                    "ls $(git rev-parse --show-toplevel)", "time make", "xargs rm a.txt",
                    "git commit -m 'fix > .git/config handling'", "echo x > docs/info/attributes.md",
                    "cat .git/config", "python3 -m unittest", "python3 --version", "bash scripts/x.sh",
                    "git -C 'my dir' config --get a.b", "git config --file 'my file' --get a.b",
                    "git config --get-color a.b red", "git config --get-colorbool color.diff true",
                    "bash -c 'git status'", "git -c core.fsmonitor=x status"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_unknown_wrapper_options_are_rejected(self):
        verdict, kind, hint = bash("command " * 9 + "ls")
        self.assertEqual((verdict, kind), (REJECT, "rejected"))
        self.assertIn("without wrappers", hint)

    def test_wrapped_config_writes_are_rejected(self):
        for cmd in ("FOO=1 git config a.b c", "/usr/bin/git config a.b c", "command git config a.b c",
                    "timeout 5 git config a.b c", "xargs git config a.b c", "bash -c 'git config a.b c'",
                    "eval git config a.b c", "git --config-env x=HOME config a.b c", "git config --unset-a a.b",
                    "git config --remove-sec a", "git config --ed", "git config -ef x", "git config --rep a b"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)

    def test_aliases_are_rejected(self):
        self.assertIn("aliases", bash("git -c alias.c=config c a.b v")[2])
        self.assertIn("aliases", bash("git --config-env=alias.c=X c")[2])

    def test_interpreter_stdin_and_script_files_are_not_inspected(self):
        for cmd in ("python3 <<'EOF'\nprint(1)\nEOF", "curl x | bash", "cat x | python3 -", "node < x.js"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_shell_grammar_does_not_hide_the_program(self):
        for cmd in (f"( {self.PUSH} )", f"({self.PUSH})", f"{{ {self.PUSH}; }}", f"! {self.PUSH}",
                    f"if true; then {self.PUSH}; fi", f"while true; do {self.PUSH}; done",
                    f"echo $({self.PUSH})", f"echo `{self.PUSH}`", f"echo \"$(echo $({self.PUSH}))\""):
            self.assertEqual(bash(cmd)[0], STOP, cmd)
        for cmd in ("(git config a b)", "{ git config a b; }", "echo $(git config a b)", "echo `git remote add o u`"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)
        for cmd in ("g() { git status; }", "g(){ git status; }", "function g { git status; }"):
            self.assertIn("script file", bash(cmd)[2], cmd)
        self.assertEqual(bash('git commit -m "$(cat <<\'EOF\'\nuse $(x) here\nEOF\n)"')[0], ONCE)

    def test_more_wrappers_and_shell_strings(self):
        for cmd in ("sudo -u x " + self.PUSH, f"doas {self.PUSH}", f"ionice -c3 {self.PUSH}", f"chrt -i 0 {self.PUSH}",
                    f"setsid {self.PUSH}", f"unbuffer {self.PUSH}", f"flock /tmp/l {self.PUSH}",
                    f"taskset 1 {self.PUSH}", f"taskset -c 0 {self.PUSH}", f"strace -f -o t {self.PUSH}",
                    f"nix develop -c {self.PUSH}", f"nix shell nixpkgs#git -c {self.PUSH}",
                    f"watch -n1 '{self.PUSH}'", f"script -qc '{self.PUSH}' /dev/null", f"su -c '{self.PUSH}'",
                    f"busybox sh -c '{self.PUSH}'", f"ksh -c '{self.PUSH}'", f"fish -c '{self.PUSH}'",
                    f"bash -O extglob -c '{self.PUSH}'", f"bash --rcfile x -c '{self.PUSH}'",
                    f"bash -c -- '{self.PUSH}'", f"echo x | unknownwrap {self.PUSH}"):
            self.assertEqual(bash(cmd)[0], STOP, cmd)
        self.assertEqual(bash("unknownwrap git config a b")[:2], (REJECT, "rejected"))

    def test_xargs_supplies_unseen_arguments(self):
        for cmd in ("echo a b | xargs git config", "echo add o u | xargs git remote"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)
        self.assertEqual(bash("git ls-files | xargs git log")[0], ONCE)

    def test_links_into_git_dirs_and_process_substitution(self):
        self.assertEqual(bash("ln -s ../main/.git/config l")[:2], (REJECT, "rejected"))
        self.assertEqual(bash("cat <(git config a b)")[:2], (REJECT, "rejected"))
        self.assertEqual(bash(f"cat <({self.PUSH})")[0], STOP)
        self.assertEqual(bash("diff <(ls a) <(ls b)")[0], ONCE)
        self.assertEqual(bash("ln -s a b")[0], ONCE)

    def test_privilege_escalation_stops(self):
        for cmd in ("sudo true", "env A=1 sudo ls", "doas ls", "command sudo ls", "nice sudo -u x ls"):
            self.assertEqual(bash(cmd)[0], STOP, cmd)
        self.assertEqual(bash("sudo true")[2], "privilege escalation")
        self.assertEqual(bash("command -v sudo")[0], ONCE)

    def test_command_lookups_run_nothing(self):
        for cmd in ("command -v python3", "command -V git", "command -v git"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_reads_of_git_paths_pass(self):
        for cmd in ("bash -c 'cat .git/HEAD'", "cp .git/config build/x", "cp -t build src.txt"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)
        self.assertEqual(bash("cp -t .git/hooks x")[:2], (REJECT, "rejected"))

    def test_nested_shell_strings_stop_past_the_depth_limit(self):
        cmd = "git status"
        for _ in range(5):
            cmd = "bash -c " + "'" + cmd.replace("'", "'\\''") + "'"
        self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"))

    def test_other_writers_into_git_paths_are_rejected(self):
        for cmd in ("cp x .git/config", "mv x ../repo.git/config", "ln -sf x .git", "install x .bare/hooks/h",
                    "dd if=x of=.git/config", "sed -i s/a/b/ .git/config", "sed --in-place s/a/b/ .git",
                    "perl -pi -e 's/a/b/' .git/config", "truncate -s 0 .git/config",
                    "tee x .git/config", "python3 -c \"open('.git/config','w')\"", "cp x ~/.gitconfig",
                    "cp x $HOME/.gitconfig", "cp x ~/.config/git/config", "echo x >| .git/config",
                    "echo x >>.git/config", "echo x 2> .bare/hooks/h", "cd .git", "pushd ../.bare",
                    "echo x > ~/.gitconfig"):
            self.assertEqual(bash(cmd)[:2], (REJECT, "rejected"), cmd)
        for cmd in ("sed -n p .git/config", "cp x .gitignore", "cp x docs/.github/a.md", "echo x 2>&1"):
            self.assertEqual(bash(cmd)[0], ONCE, cmd)

    def test_a_forbidden_command_beside_a_nested_reject_still_stops(self):
        self.assertEqual(bash("bash -c 'git config a b'; git push --force origin main")[0], STOP)
        self.assertEqual(bash(f"git config a b; bash -c '{self.PUSH}'")[0], STOP)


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


class ContinuationsAndContext(unittest.TestCase):
    OUT = "/home/u/elsewhere"

    def test_continuation_inside_a_word_or_after_a_redirect_rejects(self):
        for cmd in ("echo x > \\\n%s/f", "echo x >\\\n%s/f", "echo x >\\\n %s/f",
                    "echo x > \\\n~/.bashrc", "echo x > ..\\\n/elsewhere/f",
                    "echo x > .\\\n./elsewhere/f", "rm -f .\\\n./elsewhere/f",
                    "cp a .\\\n./elsewhere/f"):
            with self.subTest(cmd=cmd):
                self.assertEqual(bash(cmd.replace("%s", self.OUT))[0], "reject")

    def test_context_is_an_optional_value(self):
        for tool in ("cp", "mv", "install"):
            with self.subTest(tool=tool):
                self.assertEqual(bash(f"{tool} a --context {self.OUT}/x")[0], "reject")

    def test_ordinary_forms_still_pass(self):
        for cmd in ("cp a b \\\n  build/", "cp --context=x a build/"):
            with self.subTest(cmd=cmd):
                self.assertEqual(bash(cmd)[0], "once")


class ClobberAndOddTargets(unittest.TestCase):
    OUT = "/home/u/elsewhere"

    def test_clobber_redirects_and_odd_targets_reject(self):
        for cmd in ("echo x >! ~/.zshrc", "echo x >>! %s/f", "echo x >? %s/f", "zsh -c 'echo x >! ~/.zshrc'",
                    "mkdir '(' && echo x > '(/../../out/f'", "mkdir '(' && echo x | tee '(/../../out/f'",
                    "mkdir '(' && cp a '(/../../out/f'", "echo x > (sub)/../../f"):
            with self.subTest(cmd=cmd):
                self.assertEqual(bash(cmd.replace("%s", self.OUT))[0], "reject")

    def test_proc_and_dev_targets_reject_unread(self):
        # /proc/self resolves in the engine's process, not the shell's, so the target is never read as a path.
        for cmd in ("cd .. && echo x > /proc/self/cwd/f", "echo x > /dev/fd/../cwd/f"):
            with self.subTest(cmd=cmd):
                self.assertEqual(bash(cmd)[:3], (REJECT, "rejected", UNRESOLVED_WRITE_HINT))

    def test_ordinary_forms_still_pass(self):
        for cmd in ("echo x >! out.txt", "cat <(ls) > out.txt", "diff <(a) <(b)", "ls 2>/dev/null",
                    "echo x >/dev/stderr", "echo x >/dev/fd/3", "ls 2>&1"):
            with self.subTest(cmd=cmd):
                self.assertEqual(bash(cmd)[0], "once")


if __name__ == "__main__":
    unittest.main()
