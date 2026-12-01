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


class _Scanner:
    """The state of one `strip_heredocs` pass: kept text, pending bodies, open frames, quoting, and the cursor."""

    def __init__(self, command: str, bodies: list[str] | None) -> None:
        self.command = command
        self.bodies = bodies
        self.out: list[str] = []
        self.pending: list[tuple[str, bool, bool]] = []  # (delimiter, strip tabs, quoted), in order on the line
        self.frames: list[tuple[str, int, str]] = []  # open substitutions: (saved quote, depth, "`", "(" or "{")
        self.quote = ""
        self.opaque = False
        self.word_break = True  # the last unescaped character ended a word, so `#` would start a comment
        self.in_tick = False
        self.i = 0

    def run(self) -> str:
        """Read every character, then refuse an unclosed frame or an unterminated here-document."""
        while self.i < len(self.command):
            self.step()
        if self.frames:
            raise Unparsable(UNCLOSED_SUBSTITUTION_MSG)
        if self.pending:
            raise Unparsable(NO_TERMINATOR_MSG)
        return "".join(self.out)

    def step(self) -> None:
        """Read one character: the constructs first, then quotes, comments, here-documents, frames, plain text."""
        self._head()
        c = self.command[self.i]
        if self._escaped(c) or self._tick(c):
            return
        if self._dollar_open() or self._quoted(c):
            return
        if self._comment(c):
            return
        self._rest(c)

    def _head(self) -> None:
        """Refuse the constructs checked before the character dispatch, and note an opaque run."""
        command = self.command
        if command.startswith("$'", self.i) and not self.quote:
            raise Unparsable(ANSI_C_QUOTING_MSG)
        if not self.opaque and command.startswith(OPAQUE, self.i):
            self.opaque = True
        self.in_tick = any(f[2] == "`" for f in self.frames)
        if self._case_in_substitution():
            raise Unparsable(CASE_IN_SUBSTITUTION_MSG)

    def _case_in_substitution(self) -> bool:
        """Whether a `case` word starts inside a `$(...)` frame, which this scanner does not read."""
        command = self.command
        return (self.word_break and not self.quote and command.startswith("case", self.i)
                and not command[self.i + 4:self.i + 5].isalnum() and any(f[2] == "(" for f in self.frames))

    def _escaped(self, c: str) -> bool:
        """Keep an escaped character, including the escaped newline that joins two lines."""
        if not (c == "\\" and self.quote != "'" and self.i + 1 < len(self.command)):
            return False
        if self.in_tick:
            raise Unparsable(BACKTICK_BACKSLASH_MSG)
        self.out.append(self.command[self.i:self.i + 2])  # an escaped newline joins lines; it never starts a body
        self.word_break = self.word_break if self.command[self.i + 1] == "\n" else False
        self.i += 2
        return True

    def _tick(self, c: str) -> bool:
        """Close an open backtick frame, or open a new one."""
        if not (c == "`" and (self.quote != "'" or (self.frames and self.frames[-1][2] == "`"))):
            return False
        if self.frames and self.frames[-1][2] == "`":  # the closing backtick
            self.quote = self.frames.pop()[0]
            self.word_break = False
        else:
            self.frames.append((self.quote, 0, "`"))
            self.quote, self.word_break = "", True
        self.out.append(c)
        self.i += 1
        return True

    def _dollar_open(self) -> bool:
        """Open a `$(`, `<(`, `>(` or `${` frame outside a single quote."""
        command = self.command
        if self.quote != "'" and (command.startswith("$(", self.i)
                                  or (not self.quote and command.startswith(("<(", ">("), self.i))):
            self.frames.append((self.quote, 0, "("))
            self.quote, self.word_break = "", True
            self.out.append(command[self.i:self.i + 2])
            self.i += 2
            return True
        if self.quote != "'" and command.startswith("${", self.i):
            self.frames.append((self.quote, 0, "{"))
            self.quote, self.word_break = "", False
            self.out.append("${")
            self.i += 2
            return True
        return False

    def _quoted(self, c: str) -> bool:
        """Keep a quote character: closing an open quote, or opening a new one outside a frame."""
        if self.quote:
            if c == self.quote:
                self.quote = ""
            self.word_break = False
        elif c in "'\"":
            if any(f[0] for f in self.frames):  # the later split reads quotes without frames and would disagree
                raise Unparsable(QUOTE_IN_SUBSTITUTION_MSG)
            self.quote = c
            self.word_break = False
        else:
            return False
        self.out.append(c)
        self.i += 1
        return True

    def _comment(self, c: str) -> bool:
        """Drop a comment run to the end of its line."""
        if not (c == "#" and self.word_break):
            return False
        if self.in_tick:
            raise Unparsable(BACKTICK_COMMENT_MSG)
        command, i = self.command, self.i
        while i < len(command) and command[i] != "\n":  # a comment runs to the end of the line; drop it
            i += 1
        self.i = i
        return True

    def _heredoc_op(self) -> bool:
        """Consume a `<<` operator: keep its text, and queue the body of a plain or quoted delimiter."""
        if not self.command.startswith("<<", self.i):
            return False
        command = self.command
        start = self.i
        i = self.i
        while i < len(command) and command[i] == "<":
            i += 1
        self.out.append(command[start:i])
        self.word_break = True
        if i - start == HEREDOC_OP_LEN:  # `<<<` is a here-string
            m = HEREDOC.match(command, i)
            if self.opaque or self.in_tick or not m:
                raise Unparsable(HEREDOC_OPAQUE_MSG)
            self.pending.append((m.group(3) or m.group(4), m.group(1) == "-", "\\" in m.group(0) or bool(m.group(2))))
            self.out.append(m.group(0))
            i = m.end()
        self.i = i
        return True

    def _paren_op(self, c: str) -> bool:
        """Count a nested `(`, or close a `$(...)` frame at the `)` that ends it."""
        if not (c in "()" and self.frames and self.frames[-1][2] == "("):
            return False
        if c == "(":
            self.frames[-1] = (self.frames[-1][0], self.frames[-1][1] + 1, self.frames[-1][2])
            self.word_break = True
        elif self.frames[-1][1]:
            self.frames[-1] = (self.frames[-1][0], self.frames[-1][1] - 1, self.frames[-1][2])
            self.word_break = True
        else:  # the `)` that closes the substitution leaves the word open
            self.quote = self.frames.pop()[0]
            self.word_break = False
        return True

    def _brace_op(self, c: str) -> bool:
        """Count a nested `{`, or close a `${...}` frame at the `}` that ends it."""
        if not (c in "{}" and self.frames and self.frames[-1][2] == "{"):
            return False
        if c == "{":
            self.frames[-1] = (self.frames[-1][0], self.frames[-1][1] + 1, self.frames[-1][2])
        elif self.frames[-1][1]:
            self.frames[-1] = (self.frames[-1][0], self.frames[-1][1] - 1, self.frames[-1][2])
        else:
            self.quote = self.frames.pop()[0]
        self.word_break = False
        return True

    def _plain(self, c: str) -> None:
        """A kept character with no special meaning: it ends a word when it is one of the shell's separators."""
        self.word_break = c in " \t\n;&|()<>" and not (self.frames and self.frames[-1][2] == "{")

    def _rest(self, c: str) -> None:
        """The constructs that let the character be kept, then the character itself."""
        if self._heredoc_op():
            return
        if not (self._paren_op(c) or self._brace_op(c)):
            self._plain(c)
        self._emit(c)

    def _emit(self, c: str) -> None:
        """Keep the character, move past it, and drop the here-document bodies a finished line opens."""
        self.out.append(c)
        self.i += 1
        if c == "\n" and not self.quote and self.pending:
            self.i = self._bodies(self.i)
            self.pending = []

    def _bodies(self, i: int) -> int:
        """Consume every here-document body pending at a line end, and return where the scan continues."""
        n = len(self.command)
        for word, dash, quoted in self.pending:
            while True:
                if i >= n:
                    raise Unparsable(NO_TERMINATOR_MSG)
                j = self.command.find("\n", i)
                j = n if j < 0 else j
                line, i = self.command[i:j], j + 1
                if self._body_ends(line, word, dash, quoted):
                    break
                if self.bodies is not None:
                    self.bodies.append(line)
        return i

    def _body_ends(self, line: str, word: str, dash: bool, quoted: bool) -> bool:
        """Whether a body line is the terminator; a construct the scanner cannot read inside a body raises."""
        if (line.lstrip("\t") if dash else line) == word:
            return True
        if not quoted and ("$(" in line or "`" in line or line.endswith("\\")):
            raise Unparsable(HEREDOC_BODY_MSG)
        return False


def strip_heredocs(command: str, bodies: list[str] | None = None) -> str:
    """Drop here-document bodies: their text is data written to a file, not a command.

    Only a bare `<<` or `<<-` outside quotes and comments starts one; `<<<` and quoted text do not.
    The operator itself stays, so a reader still sees that a here-document was used. Comment text
    is dropped, so it cannot join the next line. A terminator matches the whole line (`<<-` strips
    leading tabs). Each dropped body line is appended to `bodies`, so the caller can still check it.
    Raises `Unparsable` for syntax it does not read: a missing terminator, a delimiter that is not
    one plain or quoted word, a `<<` after a construct in `OPAQUE`, and `$'...'` quoting.
    """
    return _Scanner(command, bodies).run()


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


def _skip_spaces(text: str, i: int) -> int:
    """The position just after the spaces and tabs at `i`."""
    while text[i:i + 1] in (" ", "\t"):
        i += 1
    return i


def _names_file(word: str, dup: bool) -> bool:
    """Whether the word after the operator names a file: `>&1` and `>&-` copy a descriptor instead."""
    return bool(word) and not (dup and re.fullmatch(r"\d+|-", word))


def _sub_after_gap(text: str, i: int, gap: int, word: str) -> bool:
    """Whether `> (cmd)` hides a substitution where a written file was expected."""
    return not word and i > gap and text[i:i + 1] == "("


def _redirect(text: str, i: int, out: list[str]) -> int:
    """Consume the `>` operator at `i`, name the word it writes to in `out`, and return where scanning goes on."""
    while text[i:i + 1] in (">", "|"):
        i += 1
    dup = text[i:i + 1] == "&"
    i += dup
    clobber = text[i:i + 1] in ("!", "?")  # zsh `>!`, fish `>?` write the next word; bash reads a word `!` or a glob
    gap = i
    i = _skip_spaces(text, i)
    word, i = _word(text, i)
    if _names_file(word, dup):
        out.append(word)
    if clobber:
        i = _skip_spaces(text, i)
        word, i = _word(text, i)
        out.append(word)
    elif _sub_after_gap(text, i, gap, word):
        out.append("$(")  # zsh `> (sub)/..`: not a process substitution, cannot be checked
    return i


def redirect_targets(text: str) -> list[str]:
    """The word after every unquoted `>` in `text` (here-document bodies and comments already dropped).

    Covers `>`, `>>`, `>|`, `>&file`, `&>` and `n>`, glued to the word before or not. `>&` followed by a number or
    `-` copies a descriptor and names no file. zsh `>!` and fish `>?` also name the word after the mark. `>(cmd)` is a process substitution, decided as a command of its own.
    """
    out: list[str] = []
    i, quote = 0, ""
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
            i = _redirect(text, i, out)
        else:
            i += 1
    return out
