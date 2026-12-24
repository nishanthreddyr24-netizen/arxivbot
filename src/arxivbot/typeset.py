"""The paper itself, as blocks a browser can lay out, with every offset kept.

A quote is worth more in place than on its own. To highlight one in the
running text the page needs that text, and it needs to know which characters
of the LaTeX each piece came from, because that is how a claim's evidence is
addressed. So this is not a general LaTeX converter: it is a small one that
never loses track of where it is.

Every inline token is ``{"t": kind, "v": text, "s": start, "e": end}`` over
``Document.tex``. For plain text ``len(v) == e - s`` always holds, which lets
the page cut a token exactly at the edge of a quote. Anything rewritten on the
way through - a ligature, an accent, an expanded macro - becomes its own token
spanning the source it replaced.

What it does not understand it drops, and it never raises: a paper with one
strange macro in it should still be readable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from arxivbot.ingest.latex import Document, _balanced, _clean_title

# --------------------------------------------------------------- macros ---

_MACRO = re.compile(
    r"\\(?:re)?newcommand\*?\s*\{?\s*\\(?P<name>[A-Za-z]+)\s*\}?\s*(?:\[(?P<args>\d)\])?"
    r"(?:\s*\[(?P<default>[^\]]*)\])?\s*(?=\{)"
    r"|\\providecommand\*?\s*\{?\s*\\(?P<pname>[A-Za-z]+)\s*\}?\s*(?:\[(?P<pargs>\d)\])?\s*(?=\{)"
    r"|\\def\s*\\(?P<dname>[A-Za-z]+)\s*(?P<dargs>(?:#\d)*)\s*(?=\{)"
    r"|\\DeclareMathOperator(?P<star>\*?)\s*\{?\s*\\(?P<oname>[A-Za-z]+)\s*\}?\s*(?=\{)"
)


@dataclass(slots=True)
class Macro:
    body: str
    args: int = 0


def macros(doc: Document) -> dict[str, Macro]:
    """The paper's own commands. KaTeX cannot typeset `\\bmu` without them."""
    found: dict[str, Macro] = {}
    styles = [t for n, t in doc.files.items() if n.lower().endswith((".sty", ".cls"))]
    # The paper's own preamble last, so it wins over a style file.
    for text in (*(s for s in styles if len(s) < 60_000), doc.tex):
        for match in _MACRO.finditer(text):
            name = match["name"] or match["pname"] or match["dname"] or match["oname"]
            body, _ = _balanced(text, match.end())
            if len(body) > 400 or f"\\{name}" in body:
                continue  # layout machinery, or defined in terms of itself
            if match["oname"]:
                body = f"\\operatorname{match['star']}{{{body}}}"
            count = match["args"] or match["pargs"] or 0
            if match["dargs"]:
                count = match["dargs"].count("#")
            found[name] = Macro(body.strip(), int(count))
    return found


def layouts(tex: str) -> dict[str, tuple[int, int]]:
    """Commands that stand for a whole figure or table, and where each is.

    Some authors define every figure in the preamble and drop `\\myfigure` into
    the text. The body is ordinary source at an ordinary address, so it can be
    laid out from where it was written.
    """
    found = {}
    for match in _MACRO.finditer(tex):
        name = match["name"] or match["pname"] or match["dname"]
        if not name or match["args"] or match["pargs"] or match["dargs"]:
            continue
        body, after = _balanced(tex, match.end())
        if "\\begin{" in body and f"\\{name}" not in body:
            start = tex.index("{", match.end()) + 1
            found[name] = (start, start + len(body))
    return found


# ---------------------------------------------------------------- inline ---

_STYLES = {
    "textbf": "b", "bf": "b", "mathbf": "b", "textit": "i", "emph": "i",
    "textsl": "i", "texttt": "c", "textsc": "", "text": "", "textrm": "",
    "textsf": "", "mbox": "", "hbox": "", "underline": "", "textnormal": "",
    "textup": "", "uline": "", "ensuremath": "",
}
_CITES = re.compile(r"^(?:no)?[cC]ite[a-zA-Z]*$|^(?:paren|text|auto|foot)cite[s]?$")
_REFS = {"ref", "eqref", "cref", "Cref", "autoref", "secref", "figref", "tabref", "eqnref"}

# Commands that swallow this many brace groups and print nothing.
_SILENT = {
    "label": 1, "vspace": 1, "hspace": 1, "includegraphics": 1, "color": 1,
    "setlength": 2, "addtolength": 2, "setcounter": 2, "addtocounter": 2,
    "input": 1, "include": 1, "bibliographystyle": 1, "thispagestyle": 1,
    "pagestyle": 1, "phantomsection": 0, "captionsetup": 1, "rowcolor": 1,
    "cellcolor": 1, "definecolor": 3, "linewidth": 0, "index": 1,
    "footnotemark": 0, "thanks": 1, "hypersetup": 1, "renewcommand": 2,
    "newcommand": 2, "resizebox": 2, "scalebox": 1, "raisebox": 1,
    "multirow": 2, "tag": 1, "adjustbox": 1, "cmidrule": 1, "cline": 1,
}
_SYMBOLS = {
    "ldots": "\u2026", "dots": "\u2026", "textellipsis": "\u2026", "S": "\u00a7", "P": "\u00b6",
    "copyright": "\u00a9", "textregistered": "\u00ae", "texttrademark": "\u2122",
    "textasciitilde": "~", "textbackslash": "\\", "textbar": "|", "ss": "\u00df", "ae": "\u00e6",
    "AE": "\u00c6", "o": "\u00f8", "O": "\u00d8", "l": "\u0142", "L": "\u0141", "aa": "\u00e5", "i": "\u0131",
    "textdagger": "\u2020", "dag": "\u2020", "ddag": "\u2021", "quad": " ", "qquad": " ",
    "textendash": "\u2013", "textemdash": "\u2014", "textquotedblleft": "\u201c",
    "textquotedblright": "\u201d", "xspace": "", "eg": "e.g.", "ie": "i.e.", "etal": "et al.",
    "TeX": "TeX", "LaTeX": "LaTeX", "textgreater": ">", "textless": "<",
    "checkmark": "\u2713", "cmark": "\u2713", "xmark": "\u2717", "textbullet": "\u2022",
    "newline": " ", "linebreak": " ", "par": " ", "slash": "/", "degree": "\u00b0",
}
_ACCENTS = {
    "'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303",
    "=": "\u0304", ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b",
    "c": "\u0327", "k": "\u0328", "r": "\u030a",
}
_RUN = re.compile(r"[^\\${}~`'\-\s%&#^_]+")
_SPACE = re.compile(r"\s+")
_NAME = re.compile(r"\\([A-Za-z]+)\*?")

Token = dict


class _Inline:
    def __init__(self, tex: str, commands: dict[str, Macro]) -> None:
        self.tex = tex
        self.commands = commands

    def group(self, at: int, end: int) -> tuple[int, int, int] | None:
        """The brace group at or just after ``at``: inner start, inner end, after."""
        while at < end and self.tex[at] in " \t\n":
            at += 1
        if at >= end or self.tex[at] != "{":
            return None
        inner, after = _balanced(self.tex, at)
        return at + 1, at + 1 + len(inner), after

    def optional(self, at: int, end: int) -> int:
        """Past any ``[...]`` that follows."""
        while at < end and self.tex[at] == "[":
            close = self.tex.find("]", at, end)
            if close == -1:
                return at
            at = close + 1
        return at

    def scan(self, at: int, end: int, style: str = "", depth: int = 0) -> list[Token]:
        out: list[Token] = []
        tex = self.tex

        def put(kind: str, value, start: int, stop: int, **extra) -> None:
            token = {"t": kind, "v": value, "s": start, "e": stop, **extra}
            if style:
                token["f"] = style
            last = out[-1] if out else None
            if (
                kind == "x" and last and last["t"] == "x"
                and last["e"] == start and last.get("f", "") == style
            ):
                last["v"] += value
                last["e"] = stop
                return
            out.append(token)

        while at < end:
            char = tex[at]

            if match := _RUN.match(tex, at, end):
                put("x", match.group(0), at, match.end())
                at = match.end()
                continue
            if match := _SPACE.match(tex, at, end):
                # Kept as long as the source is, so offsets still line up; the
                # browser collapses the run.
                put("x", " " * (match.end() - at), at, match.end())
                at = match.end()
                continue

            if char == "$":
                # Display maths has already been taken out by the block pass.
                close = at + 1
                while close < end and (tex[close] != "$" or tex[close - 1] == "\\"):
                    close += 1
                put("m", tex[at + 1 : close].strip(), at, min(close + 1, end))
                at = close + 1
                continue
            if char == "~":
                put("r", "\u00a0", at, at + 1)
                at += 1
                continue
            if char == "-":
                run = 1
                while at + run < end and tex[at + run] == "-" and run < 3:
                    run += 1
                put("x" if run == 1 else "r", "-\u2013\u2014"[run - 1], at, at + run)
                at += run
                continue
            if char in "`'":
                double = tex[at : at + 2] == char * 2
                value = {"`": "\u2018\u201c", "'": "\u2019\u201d"}[char][double]
                put("r", value, at, at + 1 + double)
                at += 1 + double
                continue
            if char != "\\":
                if char in "^_&#%":
                    put("x", char if char != "&" else " ", at, at + 1)
                at += 1
                continue

            at = self.command(at, end, style, depth, put, out)
        return out

    def command(self, at: int, end: int, style: str, depth: int, put, out) -> int:
        tex = self.tex
        match = _NAME.match(tex, at, end)
        if not match:
            nxt = tex[at + 1 : at + 2]
            if nxt == "(":
                close = tex.find("\\)", at, end)
                close = end if close == -1 else close
                put("m", tex[at + 2 : close].strip(), at, min(close + 2, end))
                return close + 2
            if nxt in _ACCENTS and nxt not in "ucvHkr":
                return self.accent(at, at + 2, end, nxt, put)
            if nxt == "\\":
                put("r", " ", at, at + 2)
                return self.optional(at + 2, end)
            if nxt in "%&#_{}$":
                put("r", nxt, at, at + 2)
            elif nxt in ", ;:/!":
                put("r", "" if nxt in "!/" else " ", at, at + 2)
            return at + 2

        name, after = match.group(1), match.end()
        if name in _STYLES:
            if found := self.group(after, end):
                mark = "".join(sorted(set(style + _STYLES[name])))
                out.extend(self.scan(found[0], found[1], mark, depth))
                return found[2]
            return after
        if _CITES.match(name):
            stop = self.optional(after, end)
            if found := self.group(stop, end):
                keys = [k.strip() for k in tex[found[0] : found[1]].split(",") if k.strip()]
                if not name.startswith("nocite"):
                    put("cite", keys, at, found[2], **({"p": 1} if "p" in name else {}))
                return found[2]
            return after
        if name in _REFS or (name.endswith("ref") and name != "href" and name not in self.commands):
            if found := self.group(after, end):
                labels = [k.strip() for k in tex[found[0] : found[1]].split(",")]
                put("ref", labels[0], at, found[2])
                return found[2]
            return after
        if name in ("url", "href", "footnote", "textcolor", "multicolumn"):
            return self.wrapped(name, at, after, end, style, depth, put, out)
        if name == "iftoggle" and (switch := self.group(after, end)):
            # One source, two versions of a sentence: keep the one that was on.
            yes = self.group(switch[2], end)
            no = self.group(yes[2], end) if yes else None
            chosen = yes if f"\\toggletrue{{{tex[switch[0] : switch[1]]}}}" in tex else no
            if chosen:
                out.extend(self.scan(chosen[0], chosen[1], style, depth))
            return (no or yes or switch)[2]
        if name in _SILENT:
            stop = self.optional(after, end)
            for _ in range(_SILENT[name]):
                found = self.group(stop, end)
                if not found:
                    break
                stop = self.optional(found[2], end)
            return stop
        if name in _SYMBOLS and name not in self.commands:
            put("r", _SYMBOLS[name], at, after)
            return after
        if name in _ACCENTS and self.group(after, end):
            return self.accent(at, after, end, name, put)
        if (macro := self.commands.get(name)) and depth < 5:
            return self.expand(macro, at, after, end, style, depth, put, out)
        return after

    def accent(self, at: int, after: int, end: int, mark: str, put) -> int:
        import unicodedata

        if found := self.group(after, end):
            letter, stop = self.tex[found[0] : found[1]], found[2]
        else:
            letter, stop = self.tex[after : after + 1], after + 1
        letter = letter.replace("\\i", "i").strip()[:1]
        put("r", unicodedata.normalize("NFC", letter + _ACCENTS[mark]), at, stop)
        return stop

    def wrapped(self, name, at, after, end, style, depth, put, out) -> int:
        """Commands with an argument to skip or treat specially, then a body."""
        stop = self.optional(after, end)
        first = self.group(stop, end)
        if not first:
            return after
        if name == "url":
            put("url", self.tex[first[0] : first[1]], at, first[2])
            return first[2]
        if name == "footnote":
            out.extend(self.scan(first[0], first[1], "n" + style.replace("n", ""), depth))
            return first[2]
        body = self.group(first[2], end)
        if name == "multicolumn" and body:
            body = self.group(body[2], end)
        if not body:
            return first[2]
        out.extend(self.scan(body[0], body[1], style, depth))
        return body[2]

    def expand(self, macro, at, after, end, style, depth, put, out) -> int:
        args, stop = [], self.optional(after, end) if macro.args else after
        for _ in range(macro.args):
            found = self.group(stop, end)
            if not found:
                break
            args.append(self.tex[found[0] : found[1]])
            stop = found[2]
        body = macro.body
        for index, value in enumerate(args, 1):
            body = body.replace(f"#{index}", value)
        # The tokens describe the expansion but live at the macro's address.
        for token in _Inline(body, self.commands).scan(0, len(body), style, depth + 1):
            token["s"], token["e"] = at, stop
            if token["t"] == "x":
                token["t"] = "r"
            out.append(token)
        return stop


# ---------------------------------------------------------------- blocks ---

_MATH = {"equation", "align", "gather", "multline", "eqnarray", "displaymath", "flalign", "alignat"}
_LISTS = {"itemize", "enumerate", "description", "compactitem", "compactenum", "inparaenum"}
_FLOATS = {"figure": "Figure", "wrapfigure": "Figure", "table": "Table", "wraptable": "Table",
           "algorithm": "Algorithm", "subfigure": "Figure"}
_SKIP = {"comment", "tikzpicture", "thebibliography", "filecontents", "CCSXML", "keywords", "picture"}
_LITERAL = {"verbatim", "lstlisting", "minted", "algorithmic", "algorithm2e", "Verbatim"}

_BREAK = re.compile(
    r"\\begin\s*\{(?P<env>[A-Za-z0-9]+)\*?\}|(?P<open>\\\[|\$\$)|(?P<blank>\n[ \t]*\n)"
    r"|\\(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)\*?\s*(?:\[[^\]]*\])?\s*(?=\{)"
)
_LABEL = re.compile(r"\\label\s*\{([^}]*)\}")
_NOISE = re.compile(r"\\(?:label\s*\{[^}]*\}|nonumber|notag)")


@dataclass
class Typesetter:
    doc: Document
    commands: dict[str, Macro] = field(default_factory=dict)
    blocks: list[dict] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    inline: _Inline = field(init=False)
    layouts: dict[str, tuple[int, int]] = field(init=False)
    used: re.Pattern[str] | None = field(init=False)

    def __post_init__(self) -> None:
        self.commands = macros(self.doc)
        self.inline = _Inline(self.doc.tex, self.commands)
        self.layouts = layouts(self.doc.tex)
        self.used = (
            re.compile(r"\\(" + "|".join(self.layouts) + r")(?![A-Za-z])") if self.layouts else None
        )

    def next(self, kind: str) -> str:
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return str(self.counts[kind])

    # ---- the document ----

    def run(self) -> None:
        tex, doc = self.doc.tex, self.doc
        begin = tex.find("\\begin{abstract}")
        first = doc.sections[0].start if doc.sections else len(tex)
        if 0 <= begin < first:
            close = tex.find("\\end{abstract}", begin)
            if close != -1:
                self.blocks.append({"t": "h", "level": 1, "title": "Abstract", "s": begin, "e": begin})
                self.flow(begin + len("\\begin{abstract}"), close)

        if not doc.sections:
            start = tex.find("\\begin{document}")
            self.flow(start + 16 if start != -1 else 0, self.stop(len(tex)))
            return

        numbers = [0, 0, 0, 0]
        appendix = {id(s) for s in doc.appendix()}
        lettered = False
        for section in doc.sections:
            level = section.level
            if level == 1 and id(section) in appendix and not lettered:
                lettered, numbers = True, [0, 0, 0, 0]
            number = ""
            if level <= 3:
                numbers[level - 1] += 1
                numbers[level:] = [0] * (4 - level)
                head = chr(64 + min(numbers[0], 26)) if lettered and numbers[0] else str(numbers[0])
                number = ".".join([head, *(str(n) for n in numbers[1:level])])
            if section.label:
                self.labels[section.label] = number or section.title
            self.blocks.append(
                {"t": "h", "level": level, "title": _clean_title(section.title),
                 "n": number, "s": section.start, "e": section.body_start}
            )
            self.flow(section.body_start, self.stop(section.end))

    def stop(self, end: int) -> int:
        """Not past the end of the document or into the reference list."""
        close = self.doc.tex.rfind("\\end{document}")
        if close != -1:
            end = min(end, close)
        return end

    # ---- running text ----

    def flow(self, at: int, end: int, into: list[dict] | None = None) -> None:
        out = self.blocks if into is None else into
        tex = self.doc.tex
        start = at
        while at < end:
            match = _BREAK.search(tex, at, end)
            if not match:
                break
            if match["blank"]:
                self.paragraph(start, match.start(), out)
                start = at = match.end()
                continue
            if match["open"]:
                closer = "\\]" if match["open"] == "\\[" else "$$"
                close = tex.find(closer, match.end(), end)
                if close == -1:
                    at = match.end()
                    continue
                self.paragraph(start, match.start(), out)
                self.math(match.start(), match.end(), close, close + 2, out, "")
                start = at = close + 2
                continue
            if match["env"]:
                span = self.environment(match, end)
                if span is None:
                    at = match.end()
                    continue
                self.paragraph(start, match.start(), out)
                self.dispatch(match, span, out)
                start = at = span[1]
                continue
            # A heading inside an environment's body: skip its title.
            self.paragraph(start, match.start(), out)
            _, after = _balanced(tex, match.end())
            start = at = after
        self.paragraph(start, end, out)

    def environment(self, match: re.Match[str], end: int) -> tuple[int, int] | None:
        """Where an environment's body ends, and where the text resumes."""
        name = re.escape(match["env"])
        depth = 1
        for each in re.compile(r"\\(begin|end)\s*\{" + name + r"\*?\}").finditer(
            self.doc.tex, match.end(), end
        ):
            depth += 1 if each.group(1) == "begin" else -1
            if depth == 0:
                return each.start(), each.end()
        return None

    def dispatch(self, match: re.Match[str], span: tuple[int, int], out: list[dict]) -> None:
        env, body, (close, after) = match["env"], match.end(), span
        base = env.rstrip("*")
        if base in _SKIP:
            return
        if base in _MATH:
            starred = self.doc.tex[match.start() : body].rstrip().endswith("*}")
            wrap = "" if base in ("equation", "displaymath") else (
                "aligned" if base in ("align", "eqnarray", "flalign", "alignat") else "gathered"
            )
            self.math(match.start(), body, close, after, out, wrap, numbered=not starred)
        elif base in _FLOATS:
            self.float(_FLOATS[base], match.start(), body, close, after, out)
        elif base in ("tabular", "tabularx", "tabulary", "longtable"):
            self.table(match.start(), body, close, after, out)
        elif base in _LISTS:
            self.items(env, body, close, out)
        elif base in _LITERAL:
            out.append({"t": "pre", "v": self.doc.tex[body:close].strip("\n")[:6000],
                        "s": match.start(), "e": after})
        else:
            inner = self.inline.optional(body, close)
            self.name(base, inner, close)
            self.flow(inner, close, out)

    def name(self, env: str, body: int, close: int) -> None:
        """Give a theorem or a group of equations the number it is cited by."""
        if env == "subequations":
            number = str(self.counts.get("Equation", 0) + 1)
        elif re.match(r"(?i)(thm|theorem|lem|prop|cor|def|assum|claim|remark)", env):
            number = self.next("Theorem")
        else:
            return
        # Its own label comes first; later ones belong to what is inside it.
        if label := _LABEL.search(self.doc.tex, body, min(close, body + 400)):
            self.labels.setdefault(label.group(1), number)

    # ---- the kinds of block ----

    def paragraph(self, start: int, end: int, out: list[dict]) -> None:
        if start >= end:
            return
        if self.used and (use := self.used.search(self.doc.tex, start, end)):
            self.paragraph(start, use.start(), out)
            # Taken out of the table, so each is laid out once and none can
            # lead back to itself.
            if span := self.layouts.pop(use.group(1), None):
                self.flow(*span, out)
            self.paragraph(use.end(), end, out)
            return
        tokens = self.inline.scan(start, end)
        if any(t["t"] != "x" or t["v"].strip() for t in tokens if t["v"] not in ("", "\u00a0", " ")):
            out.append({"t": "p", "c": tokens, "s": start, "e": end})

    def math(self, start, body, close, after, out, wrap, *, numbered=False) -> None:
        source = self.doc.tex[body:close]
        number = self.next("Equation") if numbered else ""
        for label in _LABEL.findall(source):
            self.labels[label] = number or str(self.counts.get("Equation", 0))
        tex = _NOISE.sub("", source).strip()
        if wrap == "aligned":
            tex = re.sub(r"^\{\d+\}", "", tex)
        # KaTeX refuses a blank line inside maths, and papers leave them there.
        tex = re.sub(r"\n\s*\n", "\n", tex)
        if tex:
            if wrap:
                tex = f"\\begin{{{wrap}}}{tex}\\end{{{wrap}}}"
            out.append({"t": "math", "v": tex, "n": number, "s": start, "e": after})

    def items(self, env: str, body: int, close: int, out: list[dict]) -> None:
        tex = self.doc.tex
        marks, depth = [], 0
        for match in re.compile(r"\\(begin|end)\s*\{|\\item(?![A-Za-z])").finditer(tex, body, close):
            if match.group(1):
                depth += 1 if match.group(1) == "begin" else -1
            elif depth == 0:
                marks.append(match)
        items = []
        for index, mark in enumerate(marks):
            stop = marks[index + 1].start() if index + 1 < len(marks) else close
            content: list[dict] = []
            self.flow(mark.end(), stop, content)
            items.append(content)
        if items:
            out.append({"t": "list", "ordered": "enum" in env, "items": items, "s": body, "e": close})

    def float(self, kind, start, body, close, after, out) -> None:
        tex = self.doc.tex
        number, caption, inner = "", [], []
        for match in re.compile(r"\\caption(?:of\{\w+\})?\*?\s*(?:\[[^\]]*\])?\s*(?=\{)").finditer(tex, body, close):
            text, _ = _balanced(tex, match.end())
            number = number or self.next(kind)
            if not caption:
                at = match.end() + 1
                caption = self.inline.scan(at, at + len(text))
        for label in _LABEL.findall(tex[body:close]):
            self.labels.setdefault(label, number)
        for match in _BREAK.finditer(tex, body, close):
            if match["env"] and match["env"].rstrip("*") in {
                "tabular", "tabularx", "tabulary", "longtable", *_LITERAL
            }:
                if span := self.environment(match, close):
                    self.dispatch(match, span, inner)
        if caption or inner:
            out.append({"t": "float", "kind": kind, "n": number, "caption": caption,
                        "c": inner, "s": start, "e": after})

    def table(self, start, body, close, after, out) -> None:
        """Rows and cells, by splitting on the two characters that mean them."""
        tex = self.doc.tex
        at = self.inline.optional(body, close)
        for _ in range(2):  # {width}{columns} or just {columns}
            if (found := self.inline.group(at, close)) and tex[at : found[0]].strip() == "{":
                at = found[2]
        rows, cells, depth, begin = [], [], 0, at
        i = at
        while i <= close:
            two = tex[i : i + 2]
            ends = i == close or (depth == 0 and two == "\\\\")
            if ends or (depth == 0 and tex[i] == "&"):
                cells.append((begin, i))
                begin = i + (2 if two == "\\\\" else 1)
                if ends:
                    rows.append(cells)
                    cells = []
                    i = begin
                    continue
            elif two in ("\\{", "\\}", "\\&"):
                i += 2
                continue
            elif i < close:
                depth += {"{": 1, "}": -1}.get(tex[i], 0)
                depth = max(depth, 0)
            i += 1

        rule = re.compile(r"\\(?:hline|toprule|midrule|bottomrule|cmidrule|cline|specialrule|addlinespace)"
                          r"(?:\([^)]*\))?(?:\{[^}]*\}){0,3}(?:\[[^\]]*\])?")
        parsed = []
        for row in rows[:80]:
            built = []
            for begin, stop in row:
                while match := re.compile(r"\s*" + rule.pattern).match(tex, begin, stop):
                    begin = match.end()
                wide = re.compile(r"\s*\\multicolumn\s*\{(\d+)\}").match(tex, begin, stop)
                cell: dict = {"c": self.inline.scan(begin, stop)}
                if wide and wide.group(1) != "1":
                    cell["span"] = int(wide.group(1))
                built.append(cell)
            if any(t["v"] for cell in built for t in cell["c"] if str(t["v"]).strip()):
                parsed.append(built)
        if parsed:
            out.append({"t": "table", "rows": parsed, "s": start, "e": after})


# ---------------------------------------------------------- bibliography ---

_BIBITEM = re.compile(r"\\bibitem\s*(?P<opt>\[)?")


_ENTRY = re.compile(r"\\entry\{([^}]+)\}(.*?)\\endentry", re.S)
_NAMES = re.compile(r"\\name\{(?:author|editor)\}\{(\d+)\}")
_FAMILY = re.compile(r"family=\{((?:[^{}]|\{[^{}]*\})*)\}")


def _plain(tex: str) -> str:
    tokens = _Inline(tex, {}).scan(0, len(tex))
    text = "".join(str(t["v"]) for t in tokens if t["t"] in "xr")
    return " ".join(text.replace("\u00a0", " ").split())


def _biblatex(text: str) -> dict[str, str]:
    """Entries of a biblatex .bbl, which lists fields instead of a label."""
    out = {}
    for match in _ENTRY.finditer(text):
        entry = match.group(2)
        names = _NAMES.search(entry)
        family = _FAMILY.search(entry, names.end()) if names else None
        if not family:
            continue
        label = _plain(family.group(1))
        count = int(names.group(1))
        if count == 2:
            second = _FAMILY.search(entry, family.end())
            label += f" and {_plain(second.group(1))}" if second else ""
        elif count > 2:
            label += " et al."
        year = re.search(r"\\field\{year\}\{(\d{4})", entry)
        out[match.group(1)] = f"{label}, {year.group(1)}" if year else label
    return out


def bibliography(doc: Document) -> dict[str, str]:
    """Citation key to what the reader sees: "Vaswani et al., 2017", or a number."""
    sources = [t for n, t in doc.files.items() if n.lower().endswith(".bbl")]
    if doc.bib_start >= 0:
        sources.append(doc.tex[doc.bib_start : doc.bib_end])
    out: dict[str, str] = {}
    for text in sources:
        out |= _biblatex(text)
        for match in _BIBITEM.finditer(text):
            at, label = match.end(), ""
            if match["opt"]:
                depth, i = 1, at
                while i < len(text) and depth:
                    depth += {"[": 1, "]": -1}.get(text[i], 0)
                    i += 1
                label, at = text[at : i - 1], i
            brace = text.find("{", at)
            if brace == -1 or brace - at > 20:
                continue
            key, _ = _balanced(text, brace)
            plain = _plain(label)
            if short := re.match(r"(.{2,60}?)\s*\((\d{4}[a-z]?)\)", plain):
                plain = f"{short.group(1).rstrip(',')}, {short.group(2)}"
            out.setdefault(key.strip(), plain if 0 < len(plain) < 60 else str(len(out) + 1))
    return out


def typeset(doc: Document) -> dict:
    """Everything the page needs to lay the paper out."""
    setter = Typesetter(doc)
    setter.run()
    return {
        "blocks": setter.blocks,
        "labels": {k: v for k, v in setter.labels.items() if v},
        "bib": bibliography(doc),
        "macros": {
            f"\\{name}": macro.body
            for name, macro in setter.commands.items()
            if len(macro.body) < 200
        },
    }
