"""Split a shell command into simple commands, so policy matches programs and arguments, not prose."""

import re
import shlex

# Unquoted runs of these characters end one simple command: `;`, `&&`, `||`, `|`, `&`, newline.
OPERATOR_CHARS = ";&|\n"

HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


class Unparsable(ValueError):
    """The command could not be tokenized (unbalanced quotes, for example)."""


def strip_heredocs(command: str) -> str:
    """Drop here-document bodies: their text is data written to a file, not a command.

    The `<<WORD` operator itself stays, so a reader still sees that a here-document was used.
    """
    out: list[str] = []
    lines = command.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        delimiters = [m.group(2) for m in HEREDOC.finditer(line)]
        i += 1
        for word in delimiters:
            while i < len(lines) and lines[i].strip() != word:
                i += 1
            i += 1  # skip the delimiter line itself
    return "\n".join(out)


def segments(command: str) -> list[list[str]]:
    """Return each simple command in `command` as its argv tokens.

    Splits on `;`, `&&`, `||`, `|`, `&`, and newlines, after dropping here-document bodies.
    Redirection operators stay as tokens. Raises `Unparsable` when quoting does not balance.
    """
    text = strip_heredocs(command).replace("\\\n", " ")  # join backslash continuations
    lexer = shlex.shlex(text, posix=True, punctuation_chars=OPERATOR_CHARS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = "#"
    result: list[list[str]] = []
    current: list[str] = []
    try:
        for token in lexer:
            if token and not token.strip(OPERATOR_CHARS):  # a run of operators and newlines
                if current:
                    result.append(current)
                current = []
            else:
                current.append(token)
    except ValueError as e:
        raise Unparsable(str(e)) from e
    if current:
        result.append(current)
    return result
