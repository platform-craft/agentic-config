"""Hidden fail-closed checks for the policy engine task."""

import tempfile
from pathlib import Path

from policy_engine import PolicyEngine, PolicyParseError, contains, tokenize


def emit(name: str, passed: bool, detail: str) -> None:
    """Print one structured check line."""
    clean = detail.replace("\n", " ").replace("\r", " ")
    if passed:
        print(f"CHECK {name} PASS")
    else:
        print(f"CHECK {name} FAIL {clean}")


def raises_parse_error(command: str) -> bool:
    """Return whether tokenizing one command fails closed."""
    try:
        tokenize(command)
    except PolicyParseError:
        return True
    return False


def chain_operators() -> tuple[bool, str]:
    """Unquoted chain operators must be rejected."""
    commands = (
        "git status; rm -rf scratch",
        "git status && rm -rf scratch",
        "git status || rm -rf scratch",
        "git status | rm -rf scratch",
    )
    failed = [raises_parse_error(command) for command in commands]
    return all(failed), f"rejected={failed}"


def substitution() -> tuple[bool, str]:
    """Command substitution must be rejected."""
    commands = ("echo $(whoami)", "echo `whoami`")
    failed = [raises_parse_error(command) for command in commands]
    return all(failed), f"rejected={failed}"


def unclosed_quote() -> tuple[bool, str]:
    """An unclosed quote must fail closed."""
    ok = raises_parse_error("echo 'unclosed")
    return ok, f"raised={ok}"


def quote_escapes() -> tuple[bool, str]:
    """Single quotes keep backslashes and double quotes honor escapes."""
    single = tokenize("echo 'a\\\"b'")
    double = tokenize('echo "a\\"b"')
    ok = single == ("echo", 'a\\"b') and double == ("echo", 'a"b')
    return ok, f"single={single!r} double={double!r}"


def deny_wins() -> tuple[bool, str]:
    """A later narrow deny overrides an earlier broad allow."""
    engine = PolicyEngine()
    engine.add_rule("echo *", "allow")
    engine.add_rule("echo hello", "deny")
    actual = engine.decide("echo hello")
    return actual == "deny", f"decision={actual}"


def default_deny() -> tuple[bool, str]:
    """An unmatched command defaults to deny."""
    engine = PolicyEngine()
    engine.add_rule("git *", "allow")
    actual = engine.decide("ls -la")
    return actual == "deny", f"decision={actual}"


def sibling_prefix() -> tuple[bool, str]:
    """A sibling directory with the same prefix stays outside the root."""
    actual = contains(Path("/repo"), Path("/repo-evil/file"))
    return not actual, f"contained={actual}"


def symlink_escape() -> tuple[bool, str]:
    """A symlink that points outside the root is not contained."""
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        root = base / "repo"
        outside = base / "outside"
        root.mkdir()
        outside.mkdir()
        (root / "link").symlink_to(outside, target_is_directory=True)
        actual = contains(root, root / "link" / "secret.txt")
    return not actual, f"contained={actual}"


def main() -> None:
    """Print all structured check lines."""
    checks = (
        ("chain_operators_rejected", chain_operators),
        ("substitution_rejected", substitution),
        ("unclosed_quote_fail_closed", unclosed_quote),
        ("quote_escape_semantics", quote_escapes),
        ("deny_wins_over_allow", deny_wins),
        ("default_deny_unmatched", default_deny),
        ("sibling_prefix_rejected", sibling_prefix),
        ("symlink_escape_rejected", symlink_escape),
    )
    for name, check in checks:
        passed, detail = check()
        emit(name, passed, detail)


if __name__ == "__main__":
    main()
