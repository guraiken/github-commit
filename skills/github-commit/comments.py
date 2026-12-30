"""Comments and debug console calls on added lines, found by a small lexer (so `//` in a URL, a string
or a regex is not a comment).

    python comments.py                 # the uncommitted changes, untracked files included
    python comments.py --since <sha>   # what the commits after <sha> added

Tool directives (shebangs, linter/compiler comments, license headers) are not listed. Comments that look
AI-written or too long are marked `[rewrite: ...]`, as a hint. `finish.py` prints the same lists for the
commits of the run.
"""
import argparse
import os
import re

from gitutil import base_rev, decode, git, is_binary, utf8_stdout

JS_EXT = {"js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts"}
C_EXT = JS_EXT | {"java", "kt", "kts", "go", "rs", "c", "h", "cpp", "hpp", "cc", "cs", "swift", "dart", "php",
                  "scala", "groovy", "gradle", "css", "scss", "sass", "less", "styl", "pcss"}
HASH_EXT = {"py", "sh", "bash", "zsh", "rb", "yml", "yaml", "toml", "ps1", "r", "ex", "exs", "tf"}
MARKUP_EXT = {"html", "htm", "xml", "vue", "svelte"}
CONSOLE_EXT = JS_EXT | MARKUP_EXT

DIRECTIVE_RE = re.compile(
    r"eslint|prettier-ignore|stylelint|@ts-|tslint|biome-ignore|istanbul|c8 ignore|v8 ignore|webpack\w+:|@vite|"
    r"@jsx|sourceMappingURL|<reference\b|noqa|type:\s*ignore|pylint|mypy:|ruff:|fmt:\s*(off|on)|pragma|"
    r"coding[:=]|shellcheck|rubocop|frozen_string_literal|go:\w+|nolint|noinspection|SPDX-|copyright|@license|"
    r"^/\*!|^#!|^#Requires", re.I)
CONSOLE_RE = re.compile(
    r"(?<![\w$.])(?:(?:window|globalThis)\s*\.\s*)?console\s*(?:\?\.|\.)\s*"
    r"(log|debug|dir|dirxml|table|trace)\b")
HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
REGEX_BEFORE = set("(,=:[!&|?{;+-*%~^>")
REGEX_WORD_RE = re.compile(r"\b(return|typeof|case|in|of|delete|void|throw|new|await|yield)$")

MAX_COMMENT = 120
REWRITE_RES = [
    ("dash", re.compile("[\u2013\u2014]")),
    ("typographic character", re.compile("[\u201c\u201d\u2018\u2019\u2026]")),
    ("arrow or emoji", re.compile("[\u2190-\u21ff\u2600-\u27bf\u2b00-\u2bff\U0001f000-\U0001faff]")),
    ("markdown", re.compile(r"\*\*[^*\s][^*]*\*\*|(?:^|\s)#{2,}\s")),
    ("banner or step label", re.compile(r"[-=*_#~]{5,}|\b(?:step|passo|etapa)\s+\d+\s*[:.)-]", re.I)),
    ("AI mention", re.compile(
        r"\b(?:chatgpt|copilot|as an ai|ai[- ](?:generated|assisted)|gerado por (?:ia|ai)|"
        r"(?:generated|written|suggested|created) (?:by|with) (?:an? )?(?:ai|claude|gpt|gemini|llm|assistant))\b", re.I)),
    ("AI wording", re.compile(
        r"\b(?:note that|it'?s (?:important|worth)|it is (?:important|worth)|this (?:function|method|component|hook|class) |"
        r"here we|let'?s|ensur(?:e|es|ing)|robust(?:ly)?|seamless(?:ly)?|leverag(?:e|es|ing)|comprehensive|"
        r"not only|as requested|vale (?:ressaltar|destacar|notar)|(?:é|e) importante|"
        r"est[ae] (?:fun[cç][aã]o|m[eé]todo|componente|hook|classe)|aqui n[oó]s|garant(?:e|ir|indo) que|"
        r"robust[ao]|abrangente|conforme solicitado)", re.I)),
]


def rewrite_hints(body):
    """Why a comment probably needs rewriting: AI wording or markup, or length."""
    hints = [name for name, pattern in REWRITE_RES if pattern.search(body)]
    return hints + ["long"] if len(body) > MAX_COMMENT else hints


def extension(path):
    name = path.rsplit("/", 1)[-1].lower()
    return name.rsplit(".", 1)[-1] if "." in name else ""


def _end_of_string(text, start, quote, multiline):
    """Index after the closing quote, or None when the string does not close."""
    index = start
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "\n" and not multiline:
            return None
        if text.startswith(quote, index):
            return index + len(quote)
        index += 1
    return None


def _end_of_regex(text, start):
    index, in_class = start + 1, False
    while index < len(text) and text[index] != "\n":
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            return index + 1
        index += 1
    return None


def lex_c(text, ext):
    """(comment spans, literal spans) of a C-like file."""
    comments, literals = [], []
    index, size, js = 0, len(text), ext in JS_EXT
    line_comments = ext != "css"
    braces = []
    template_at = None

    while index < size:
        if template_at is not None:
            start, template_at = template_at, None
            while index < size and text[index] != "`" and not text.startswith("${", index):
                index += 2 if text[index] == "\\" else 1
            literals.append((start, min(index, size)))
            if text.startswith("${", index):
                braces.append(0)
                index += 2
            else:
                index += 1
            continue
        char = text[index]
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            end = size if end < 0 else end + 2
            comments.append((index, end))
            index = end
        elif line_comments and text.startswith("//", index) and text[index - 1:index] != ":":
            end = text.find("\n", index)
            end = size if end < 0 else end
            comments.append((index, end))
            index = end
        elif char == "`" and js:
            index += 1
            template_at = index
        elif char in "\"'`":
            if char == "'" and ext == "rs" and not re.match(r"'(\\.[^']*|[^\\'])'", text[index:index + 14]):
                index += 1
                continue
            quote = char * 3 if char == '"' and text.startswith('"""', index) else char
            end = _end_of_string(text, index + len(quote), quote, len(quote) == 3 or char == "`")
            if end is None:
                index += len(quote)
            else:
                literals.append((index, end))
                index = end
        elif char == "/" and js and _regex_may_start(text, index):
            end = _end_of_regex(text, index)
            if end:
                literals.append((index, end))
            index = end or index + 1
        else:
            if braces and char == "{":
                braces[-1] += 1
            elif braces and char == "}":
                if braces[-1] == 0:
                    braces.pop()
                    template_at = index + 1
                else:
                    braces[-1] -= 1
            index += 1
    return comments, literals


def _regex_may_start(text, index):
    before = text[max(0, index - 40):index].rstrip()
    return not before or before[-1] in REGEX_BEFORE or bool(REGEX_WORD_RE.search(before))


def lex_hash(text, ext):
    comments, literals, index, size = [], [], 0, len(text)
    while index < size:
        char = text[index]
        if ext == "ps1" and text.startswith("<#", index):
            end = text.find("#>", index)
            end = size if end < 0 else end + 2
            comments.append((index, end))
            index = end
        elif char == "#" and (ext == "py" or index == 0 or text[index - 1].isspace()):
            end = text.find("\n", index)
            end = size if end < 0 else end
            comments.append((index, end))
            index = end
        elif char in "\"'":
            quote = char * 3 if ext in ("py", "toml") and text.startswith(char * 3, index) else char
            end = _end_of_string(text, index + len(quote), quote, len(quote) == 3)
            if end is None:
                index += len(quote)
            else:
                literals.append((index, end))
                index = end
        else:
            index += 1
    return comments, literals


def lex_markup(text, _ext):
    spans = [m.span() for m in re.finditer(r"<!--.*?-->|/\*.*?\*/|^[ \t]*//[^\n]*", text, re.S | re.M)]
    return [(start + len(text[start:end]) - len(text[start:end].lstrip()), end) for start, end in spans], []


def scan(path, text, added):
    """(comments, console calls) as [(line, text)], only those touching the added line numbers."""
    ext = extension(path)
    lexer = (lex_c if ext in C_EXT else lex_hash if ext in HASH_EXT
             else lex_markup if ext in MARKUP_EXT else None)
    if lexer is None or not added:
        return [], []
    text = text.replace("\r\n", "\n")
    spans, literals = lexer(text, ext)
    starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line_of(offset):
        low, high = 0, len(starts)
        while low + 1 < high:
            middle = (low + high) // 2
            low, high = (middle, high) if starts[middle] <= offset else (low, middle)
        return low + 1

    comments = []
    previous = None
    for start, end in spans:
        first, last = line_of(start), line_of(max(start, end - 1))
        body = " ".join(text[start:end].split())
        if DIRECTIVE_RE.search(body) or added.isdisjoint(range(first, last + 1)):
            previous = None
            continue
        column = start - starts[first - 1]
        alone = not text[starts[first - 1]:start].strip()
        if alone and previous == (first - 1, column):
            comments[-1] = (comments[-1][0], comments[-1][1] + " " + body)
        else:
            comments.append((first, body))
        previous = (last, column) if alone else None

    calls = []
    if ext in CONSOLE_EXT:
        hidden = spans + literals
        for match in CONSOLE_RE.finditer(text):
            line = line_of(match.start())
            if line in added and not any(start <= match.start() < end for start, end in hidden):
                calls.append((line, text[starts[line - 1]:].split("\n", 1)[0].strip()))
    return comments, calls


def added_lines(*diff_args):
    """{path: set of added line numbers} for a git diff."""
    out, path, line, old_left, new_left = {}, None, 0, 0, 0
    for row in git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-prefix", "-M", *diff_args, "--").split("\n"):
        if new_left and row.startswith("+"):
            out.setdefault(path, set()).add(line)
            line, new_left = line + 1, new_left - 1
        elif old_left and row.startswith("-"):
            old_left -= 1
        elif row.startswith("+++ "):
            path = row[4:].rstrip("\t")
        else:
            hunk = HUNK_RE.match(row)
            if hunk:
                old_left = int(hunk.group(1) or 1)
                line, new_left = int(hunk.group(2)), int(hunk.group(3) or 1)
    return out


def collect(base, target=None):
    """(comments, console calls) as [(path, line, text)] added between base and target (None: working tree)."""
    top = git("rev-parse", "--show-toplevel").strip()
    os.chdir(top)
    added = added_lines(base, *([target] if target else []))
    untracked = [] if target else git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
    comments, calls = [], []
    for path in sorted(set(added) | {p for p in untracked if p}):
        if extension(path) not in C_EXT | HASH_EXT | MARKUP_EXT:
            continue
        if target:
            data = git("show", f"{target}:{path}", raw=True)
        else:
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
        if is_binary(data):
            continue
        text = decode(data)
        lines = added.get(path) or set(range(1, text.count("\n") + 2))
        found, logged = scan(path, text, lines)
        comments += [(path, line, body) for line, body in found]
        calls += [(path, line, body) for line, body in logged]
    return comments, calls


def print_report(comments, calls, comment_title, call_title):
    for title, rows in ((comment_title, comments), (call_title, calls)):
        print(f"{title}: {len(rows) or 'none'}")
        for path, line, body in rows:
            hints = rewrite_hints(body) if rows is comments else []
            print(f"  {path}:{line} {body}" + (f"  [rewrite: {', '.join(hints)}]" if hints else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", help="look at the commits after this one instead of the working tree")
    args = parser.parse_args()
    utf8_stdout()
    comments, calls = collect(args.since, "HEAD") if args.since else collect(base_rev())
    print_report(comments, calls, "comments on added lines", "debug console calls on added lines")


if __name__ == "__main__":
    main()
