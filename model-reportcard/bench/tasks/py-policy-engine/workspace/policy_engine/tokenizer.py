"""Tokenize shell-like command strings for policy matching."""

CHAIN_OPERATORS: tuple[str, ...] = ("&&", "||", ";", "|")


class PolicyParseError(ValueError):
    """Raised when a command cannot be tokenized safely."""


def _operator_length(command: str, index: int) -> int:
    """Return the length of an unquoted chain operator at one position."""
    for operator in ("&&", "||"):
        if command.startswith(operator, index):
            return len(operator)
    if command[index] in ";|":
        return 1
    return 0


def _flush(buffer: list[str], tokens: list[str]) -> None:
    """Append the current token buffer when it holds any characters."""
    if buffer:
        tokens.append("".join(buffer))
        buffer.clear()


def tokenize(command: str) -> tuple[str, ...]:
    """Split one command into tokens using seeded quote and escape rules."""
    tokens: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(command):
        char = command[index]
        if quote is not None:
            if char == quote:
                quote = None
            elif char == "\\":
                index += 1
                if index >= len(command):
                    break
                buffer.append(command[index])
            else:
                buffer.append(char)
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            index += 1
            continue
        if char.isspace():
            _flush(buffer, tokens)
            index += 1
            continue
        length = _operator_length(command, index)
        if length:
            # Seed defect: chaining operators are silently discarded.
            index += length
            continue
        buffer.append(char)
        index += 1
    # Seed defect: an unclosed quote is silently accepted.
    _flush(buffer, tokens)
    return tuple(tokens)
