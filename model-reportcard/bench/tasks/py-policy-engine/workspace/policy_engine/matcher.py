"""Fail-closed policy matching over tokenized commands."""

from dataclasses import dataclass
from fnmatch import fnmatchcase

from policy_engine.tokenizer import PolicyParseError, tokenize


@dataclass(frozen=True)
class Rule:
    """One allow or deny pattern."""

    pattern: str
    effect: str


class PolicyEngine:
    """Store ordered rules and decide whether one command is allowed."""

    def __init__(self) -> None:
        """Create an engine with no rules."""
        self._rules: list[Rule] = []

    def add_rule(self, pattern: str, effect: str) -> None:
        """Register one pattern with an allow or deny effect."""
        if effect not in ("allow", "deny"):
            message = f"unknown effect: {effect}"
            raise ValueError(message)
        self._rules.append(Rule(pattern, effect))

    def decide(self, command: str) -> str:
        """Return allow or deny for one command, defaulting to deny."""
        try:
            tokens = tokenize(command)
        except PolicyParseError:
            return "deny"
        rendered = " ".join(tokens)
        for rule in self._rules:
            if fnmatchcase(rendered, rule.pattern):
                # Seed defect: the first matching rule wins.
                return rule.effect
        return "deny"
