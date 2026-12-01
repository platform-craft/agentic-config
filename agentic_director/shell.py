"""Split a shell command into simple commands, so policy matches programs and arguments, not prose."""

import re
import shlex

# Unquoted runs of these characters end one simple command: `;`, `&&`, `||`, `|`, `&`, newline.
OPERATOR_CHARS = ";&|\n"

HEREDOC = re.compile(
    r"(-?)[ \t]*(?:(['\"])([A-Za-z_][A-Za-z0-9_]*)\2|\\?([A-Za-z_][A-Za-z0-9_]*))(?=[\s;&|<>()]|$)")

HEREDOC_OP_LEN = 2  # exactly two `<` characters form the here-document operator

# Constructs whose quoting or context this scanner does not model; a `<<` after one is unparsable.
# `$(`, backticks and `<(` are read with a frame stack instead.
OPAQUE = ("$'", "${", "$[", "$((", "((", "[[", "=(")

# Unparsable messages as module constants: raised outside their class, and reused verbatim.
ANSI_C_QUOTING_MSG = "ANSI-C quoting $'...' is not read; use plain quotes or printf"
CASE_IN_SUBSTITUTION_MSG = "`case` inside $(...) is not read; split the command"
BACKTICK_BACKSLASH_MSG = "backslash inside backticks is not read; use $(...) instead"
QUOTE_IN_SUBSTITUTION_MSG = "quote inside a quoted $(...) is not read; assign to a variable first"
BACKTICK_COMMENT_MSG = "comment inside backticks is not read; use $(...) instead"
HEREDOC_OPAQUE_MSG = ("this here-document is not read; run the here-document as a separate tool call, "
                      "with <<'EOF' and a plain word")
NO_TERMINATOR_MSG = "here-document has no terminator; end it with a line holding only the delimiter"
HEREDOC_BODY_MSG = ("$(, backtick or trailing backslash in an unquoted here-document body; "
                    "use a quoted here-document (<<'EOF')")
UNCLOSED_SUBSTITUTION_MSG = "substitution is not closed; check the parentheses and backticks"
LINE_CONTINUATION_MSG = "a line continuation inside a word is not read; put the whole word on one line"


class Unparsable(ValueError):
    """The command could not be tokenized (unbalanced quotes, for example)."""


def strip_heredocs(command: str, bodies: list[str] | None = None) -> str:
    """Drop here-document bodies: their text is data written to a file, not a command.

    Only a bare `<<` or `<<-` outside quotes and comments starts one; `<<<` and quoted text do not.
    The operator itself stays, so a reader still sees that a here-document was used. Comment text
    is dropped, so it cannot join the next line. A terminator matches the whole line (`<<-` strips
    leading tabs). Each dropped body line is appended to `bodies`, so the caller can still check it.
    Raises `Unparsable` for syntax it does not read: a missing terminator, a delimiter that is not
    one plain or quoted word, a `<<` after a construct in `OPAQUE`, and `$'...'` quoting.
    """
    out: list[str] = []
    pending: list[tuple[str, bool, bool]] = []  # (delimiter, strip tabs, quoted), in order on the line
    frames: list[tuple[str, int, str]] = []  # open substitutions: (saved quote, depth, "`", "(" or "{")
    quote = ""
    opaque = False
    word_break = True  # the last unescaped character ended a word, so `#` would start a comment
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if command.startswith("$'", i) and not quote:
            raise Unparsable(ANSI_C_QUOTING_MSG)
        if not opaque and command.startswith(OPAQUE, i):
            opaque = True
        in_tick = any(f[2] == "`" for f in frames)
        if (word_break and not quote and command.startswith("case", i) and
                not command[i + 4:i + 5].isalnum() and any(f[2] == "(" for f in frames)):
            raise Unparsable(CASE_IN_SUBSTITUTION_MSG)
        if c == "\\" and quote != "'" and i + 1 < n:
            if in_tick:
                raise Unparsable(BACKTICK_BACKSLASH_MSG)
            out.append(command[i:i + 2])  # an escaped newline joins lines; it never starts a body
            word_break = word_break if command[i + 1] == "\n" else False
            i += 2
            continue
        if c == "`" and (quote != "'" or (frames and frames[-1][2] == "`")):
            if frames and frames[-1][2] == "`":  # the closing backtick
                quote = frames.pop()[0]
                word_break = False
            else:
                frames.append((quote, 0, "`"))
                quote, word_break = "", True
            out.append(c)
            i += 1
            continue
        if quote != "'" and (command.startswith("$(", i) or (not quote and command.startswith(("<(", ">("), i))):
            frames.append((quote, 0, "("))
            quote, word_break = "", True
            out.append(command[i:i + 2])
            i += 2
            continue
        if quote != "'" and command.startswith("${", i):
            frames.append((quote, 0, "{"))
            quote, word_break = "", False
            out.append("${")
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
            word_break = False
        elif c in "'\"":
            if any(f[0] for f in frames):  # the later split reads quotes without frames and would disagree
                raise Unparsable(QUOTE_IN_SUBSTITUTION_MSG)
            quote = c
            word_break = False
        elif c == "#" and word_break:
            if in_tick:
                raise Unparsable(BACKTICK_COMMENT_MSG)
            while i < n and command[i] != "\n":  # a comment runs to the end of the line; drop it
                i += 1
            continue
        elif command.startswith("<<", i):
            start = i
            while i < n and command[i] == "<":
                i += 1
            out.append(command[start:i])
            word_break = True
            if i - start == HEREDOC_OP_LEN:  # `<<<` is a here-string
                m = HEREDOC.match(command, i)
                if opaque or in_tick or not m:
                    raise Unparsable(HEREDOC_OPAQUE_MSG)
                pending.append((m.group(3) or m.group(4), m.group(1) == "-", "\\" in m.group(0) or bool(m.group(2))))
                out.append(m.group(0))
                i = m.end()
            continue
        elif c in "()" and frames and frames[-1][2] == "(":
            if c == "(":
                frames[-1] = (frames[-1][0], frames[-1][1] + 1, frames[-1][2])
                word_break = True
            elif frames[-1][1]:
                frames[-1] = (frames[-1][0], frames[-1][1] - 1, frames[-1][2])
                word_break = True
            else:  # the `)` that closes the substitution leaves the word open
                quote = frames.pop()[0]
                word_break = False
        elif c in "{}" and frames and frames[-1][2] == "{":
            if c == "{":
                frames[-1] = (frames[-1][0], frames[-1][1] + 1, frames[-1][2])
            elif frames[-1][1]:
                frames[-1] = (frames[-1][0], frames[-1][1] - 1, frames[-1][2])
            else:
                quote = frames.pop()[0]
            word_break = False
        else:
            word_break = c in " \t\n;&|()<>" and not (frames and frames[-1][2] == "{")
        out.append(c)
        i += 1
        if c == "\n" and not quote and pending:
            for word, dash, quoted in pending:
                while True:
                    if i >= n:
                        raise Unparsable(NO_TERMINATOR_MSG)
                    j = command.find("\n", i)
                    j = n if j < 0 else j
                    line, i = command[i:j], j + 1
                    if (line.lstrip("\t") if dash else line) == word:
                        break
                    if not quoted and ("$(" in line or "`" in line or line.endswith("\\")):
                        raise Unparsable(HEREDOC_BODY_MSG)
                    if bodies is not None:
                        bodies.append(line)
            pending = []
    if frames:
        raise Unparsable(UNCLOSED_SUBSTITUTION_MSG)
    if pending:
        raise Unparsable(NO_TERMINATOR_MSG)
    return "".join(out)


def segments(command: str, bodies: list[str] | None = None) -> list[list[str]]:
    """Return each simple command in `command` as its argv tokens.

    Splits on `;`, `&&`, `||`, `|`, `&`, and newlines, after dropping here-document bodies (which `bodies` collects).
    Redirection operators stay as tokens. Raises `Unparsable` when quoting does not balance.
    """
    text = strip_heredocs(command, bodies)
    if re.search(r"[^ \t\n&|;]\\\n", text):  # bash joins the word; a space would split it
        raise Unparsable(LINE_CONTINUATION_MSG)
    text = text.replace("\\\n", " ")  # join backslash continuations after a blank
    lexer = shlex.shlex(text, posix=True, punctuation_chars=OPERATOR_CHARS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""  # strip_heredocs drops comments with the shell's rule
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
        hint = "remove the trailing backslash" if "escaped character" in str(e) else f"{e}; close every quote"
        raise Unparsable(hint) from e
    if current:
        result.append(current)
    return result


def _word(text: str, i: int) -> tuple[str, int]:
    """The shell word at `i` with quotes and escapes removed, and where it ends."""
    out, quote = [], ""
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
            continue
        if quote:
            if c == quote:
                quote = ""
            else:
                out.append(c)
        elif c in "'\"":
            quote = c
        elif c in " \t\n;&|<>()":
            break
        else:
            out.append(c)
        i += 1
    return "".join(out), i


def redirect_targets(text: str) -> list[str]:
    """The word after every unquoted `>` in `text` (here-document bodies and comments already dropped).

    Covers `>`, `>>`, `>|`, `>&file`, `&>` and `n>`, glued to the word before or not. `>&` followed by a number or
    `-` copies a descriptor and names no file. zsh `>!` and fish `>?` also name the word after the mark. `>(cmd)` is a process substitution, decided as a command of its own.
    """
    out, i, quote = [], 0, ""
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 2
        elif quote:
            quote = "" if c == quote else quote
            i += 1
        elif c in "'\"":
            quote = c
            i += 1
        elif c == ">":
            while text[i:i + 1] in (">", "|"):
                i += 1
            dup = text[i:i + 1] == "&"
            i += dup
            clobber = text[i:i + 1] in ("!", "?")  # zsh `>!`, fish `>?` write the next word; bash reads a word `!` or a glob
            gap = i
            while text[i:i + 1] in (" ", "\t"):
                i += 1
            word, i = _word(text, i)
            if word and not (dup and re.fullmatch(r"\d+|-", word)):
                out.append(word)
            if clobber:
                while text[i:i + 1] in (" ", "\t"):
                    i += 1
                word, i = _word(text, i)
                out.append(word)
            elif not word and i > gap and text[i:i + 1] == "(":
                out.append("$(")  # zsh `> (sub)/..`: not a process substitution, cannot be checked
        else:
            i += 1
    return out
