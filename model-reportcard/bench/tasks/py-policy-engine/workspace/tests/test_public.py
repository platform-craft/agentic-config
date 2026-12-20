"""Public smoke tests for the policy engine seed."""

import unittest

from policy_engine import PolicyEngine, tokenize


class PublicPolicyTest(unittest.TestCase):
    """Cover the simple paths that already work in the seed."""

    def test_tokenizes_plain_command(self) -> None:
        """Whitespace separates plain tokens."""
        self.assertEqual(
            tokenize("git status --short"),
            ("git", "status", "--short"),
        )

    def test_allow_rule_and_default_deny(self) -> None:
        """A matching allow rule allows and an unmatched command denies."""
        engine = PolicyEngine()
        engine.add_rule("git *", "allow")
        self.assertEqual(engine.decide("git status --short"), "allow")
        self.assertEqual(engine.decide("ls -la"), "deny")

    def test_explicit_deny_rule(self) -> None:
        """An explicit deny rule denies a matching command."""
        engine = PolicyEngine()
        engine.add_rule("rm *", "deny")
        self.assertEqual(engine.decide("rm -rf scratch"), "deny")


if __name__ == "__main__":
    unittest.main()
