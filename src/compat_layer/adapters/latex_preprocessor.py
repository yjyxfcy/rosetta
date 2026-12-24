"""LaTeX preprocessor: clean up agent-generated LaTeX before translation.

Agent-generated LaTeX is often "dirty" — stray backslashes, unmatched braces,
non-standard command usage, deprecated packages. This preprocessor normalizes
it before feeding to any translator (Tylax, Pandoc, or regex).

Design principle: be conservative. Only fix what we're confident about.
When in doubt, leave it alone — the translator can handle it or fallback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class PreprocessResult:
    content: str
    fixes_applied: list[str] = field(default_factory=list)

    @property
    def fix_count(self) -> int:
        return len(self.fixes_applied)


# ============================================================================
# Individual fix functions — each returns (new_text, fix_description or None)
# ============================================================================


def _fix_unmatched_braces(text: str) -> tuple[str, str | None]:
    """Fix unmatched {} pairs by adding missing closing braces.

    Agent-generated LaTeX often has \textbf{something without closing }.
    We count braces and add missing ones at reasonable positions.
    """
    # Count braces (excluding math mode $...$ and \[...\])
    # Simple heuristic: if { count > } count, add } at end of each line
    # that seems to have unclosed braces
    open_count = text.count("{") - text.count("\\{")
    close_count = text.count("}") - text.count("\\}")
    if open_count <= close_count:
        return text, None

    # Try to find the most likely positions for missing closing braces
    # Strategy: find lines where inline commands like \textbf{, \textit{, etc.
    # appear without matching closing braces
    fixes = 0
    lines = text.split("\n")
    for i, line in enumerate(lines):
        # Count braces on this line
        line_open = line.count("{") - line.count("\\{")
        line_close = line.count("}") - line.count("\\}")
        if line_open > line_close:
            missing = line_open - line_close
            # Add closing braces at end of line (before any trailing whitespace)
            lines[i] = line.rstrip() + "}" * missing
            fixes += missing

    if fixes > 0:
        return "\n".join(lines), f"Added {fixes} missing closing braces"
    return text, None


def _fix_double_escaping(text: str) -> tuple[str, str | None]:
    """Fix double-escaped LaTeX commands like ``\\\\textbf`` -> ``\\textbf``.

    Agent sometimes over-escapes backslashes: ``\\\\section`` -> ``\\section``.
    A real ``\\\\`` line break must survive, so an escaped command is only
    collapsed when the doubled backslash is followed by a command name.
    """
    old = text
    # A table/math row break can be immediately followed by a letter-starting
    # cell (``\\Determinant``). Protect row-oriented environments before
    # collapsing doubled slashes, or the row break becomes ``\Determinant``
    # and a converter may treat the cell as a command/comment.
    protected: list[str] = []
    env_names = (
        "tabular", "tabular*", "array", "matrix", "pmatrix", "bmatrix",
        "Bmatrix", "vmatrix", "Vmatrix", "cases", "align", "align*",
        "aligned", "gather", "gather*", "gathered", "split", "multline",
        "multline*", "eqnarray", "eqnarray*",
    )
    env_pattern = re.compile(
        r"\\begin\{(" + "|".join(re.escape(name) for name in env_names)
        + r")\}.*?\\end\{\1\}", re.DOTALL
    )

    def protect(match: re.Match) -> str:
        index = len(protected)
        protected.append(match.group(0))
        return f"ROSETTA_ROW_ENV_{index}_TOKEN"

    text = env_pattern.sub(protect, text)
    # Outside row-oriented environments, `\\` followed by a command name is
    # the common accidental double escape. Newline/space row separators remain.
    text = re.sub(r"(?<!\\)\\\\(?=[a-zA-Z])", r"\\", text)
    for index, original in enumerate(protected):
        text = text.replace(f"ROSETTA_ROW_ENV_{index}_TOKEN", original)
    if text != old:
        return text, "Fixed double-escaping of LaTeX commands"
    return text, None


def _fix_stray_backslashes(text: str) -> tuple[str, str | None]:
    """Remove truly stray backslashes that aren't part of any LaTeX command.

    A backslash followed by a space or at end of line is almost always a mistake.
    LaTeX's ``\\,`` is a valid thin-space command.  Normalize it to ordinary
    whitespace before the stray-backslash rule: otherwise the comma satisfies
    that rule's punctuation lookahead and the source silently changes from a
    spacing command into a comma.  Ordinary math whitespace preserves the
    expression's operands while allowing each backend to choose its own spacing.
    """
    old = text
    # A control sequence inside \verb is data, not LaTeX syntax. Keep it out
    # of both the spacing normalization and stray-backslash cleanup.
    protected: list[str] = []
    prefix = "ROSETTA_VERB_LITERAL_"
    while prefix in text:
        prefix += "X"
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        start = text.find(r"\verb", pos)
        if start < 0:
            break
        delimiter_pos = start + len(r"\verb")
        if delimiter_pos < len(text) and text[delimiter_pos] == "*":
            delimiter_pos += 1
        if delimiter_pos >= len(text) or text[delimiter_pos].isspace():
            pos = delimiter_pos
            continue
        delimiter = text[delimiter_pos]
        end = text.find(delimiter, delimiter_pos + 1)
        if end < 0:
            pos = delimiter_pos + 1
            continue
        spans.append((start, end + 1))
        pos = end + 1
    for start, end in reversed(spans):
        index = len(protected)
        protected.append(text[start:end])
        text = text[:start] + f"{prefix}{index}__" + text[end:]

    text = re.sub(r"(?<!\\)\\,", " ", text)
    # Backslash followed by whitespace and not part of \\[optional_args]{mandatory}.
    # `(?<!\\)` / `(?!\\)` keep every backslash that belongs to a `\\` line
    # break. Without them the two rules below gang up on a table row separator:
    # the second `\` is followed by a newline (rule 1 deletes it), which leaves
    # the first `\` alone at end of line (rule 2 deletes it). The engines then
    # receive a tabular with no row boundaries at all and silently merge the
    # rows into single cells -- still compiling, so nothing ever caught it.
    # \] and \) close standard display/inline math; deleting their backslash
    # can make the converter absorb the remainder of the document into math.
    # \{ and \} are literal set braces (`$\{1,2,3\}$`); deleting the backslash
    # turns one into a grouping brace, which unbalances the math and makes the
    # converter emit `LaTeX Error` text into the artifact.
    text = re.sub(r"(?<!\\)\\(?![\\)\]\}\{])(?=\s*[\s,.;:!?)}\]])", "", text)
    # Lone backslash at end of line (not \\ line break)
    text = re.sub(r"(?<!\\)\\(?!\\)(?=\s*$)", "", text, flags=re.MULTILINE)
    for index, literal in enumerate(protected):
        text = text.replace(f"{prefix}{index}__", literal)
    if text != old:
        if re.search(r"(?<!\\)\\,", old):
            return text, "Normalized LaTeX thin spaces and removed stray backslashes"
        return text, "Removed stray backslashes"
    return text, None


def _fix_math_delimiters(text: str) -> tuple[str, str | None]:
    """Normalize math mode delimiters.

    Agent sometimes uses inconsistent math delimiters:
    - \\( ... \\)  → $...$ (inline)
    - \\[ ... \\]  → $$...$$ (display) — but keep if already standard
    - Missing $ around math commands used as text
    """
    old = text
    # Fix: \\(...\\) → $...$  (inline math)
    text = re.sub(r"\\\((.+?)\\\)", r"$\1$", text)
    # Already standard — no fix needed for \\[...\\]

    # Fix: lone \mathbb, \mathcal etc. outside math mode → wrap in $$
    # (Only do this if there's no active math mode on the line)
    # Actually this is risky — skip for now

    if text != old:
        return text, "Normalized math delimiters"
    return text, None


def _fix_verbatim_commands(text: str) -> tuple[str, str | None]:
    """Replace \\verb|...| with \\texttt{...} since Tylax struggles with \\verb.

    Also handle \\verb+...+ and \\verb!...! variants.
    """
    fixes = 0

    def _replace_verb(m):
        nonlocal fixes
        fixes += 1
        content = m.group(1)
        return f"\\texttt{{{content}}}"

    # \verb|...|  (pipe delimiter)
    text = re.sub(r"\\verb\|([^|]*)\|", _replace_verb, text)
    # \verb+...+
    text = re.sub(r"\\verb\+([^+]*)\+", _replace_verb, text)
    # \verb!...!
    text = re.sub(r"\\verb!([^!]*)!", _replace_verb, text)

    if fixes > 0:
        return text, f"Replaced {fixes} \\verb commands with \\texttt"
    return text, None


def _fix_textbackslash_in_tt(text: str) -> tuple[str, str | None]:
    """Fix \\textbackslash inside \\texttt{} — Tylax can't parse this.

    \\texttt{\\textbackslash vspace} → \\texttt{\\vspace}
    """
    old = text
    # \textbackslash followed by a word (inside texttt typically)
    text = re.sub(r"\\textbackslash\s+([a-zA-Z])", r"\\\1", text)
    # \textbackslash{}word  → \word
    text = re.sub(r"\\textbackslash\{\}([a-zA-Z])", r"\\\1", text)
    if text != old:
        return text, "Simplified \\textbackslash usage"
    return text, None


def _fix_environments(text: str) -> tuple[str, str | None]:
    """Strip or simplify problematic environments.

    - Remove \\newenvironment definitions (Tylax can't use them)
    - Convert \\begin{comment}...\\end{comment} to comments
    - Convert \\begin{proof}...\\end{proof} (no Typst native equivalent)
    """
    fixes = []

    # Remove \newenvironment{name}{begin}{end} definitions
    # These are 3-argument patterns. We strip the whole definition.
    newenv_count = len(re.findall(r"\\newenvironment\{", text))
    if newenv_count > 0:
        # Remove each \newenvironment block (they're multi-line, so use DOTALL)
        # \newenvironment{name}{...}{...}  — 3 brace groups, possibly spanning lines
        def _strip_newenv(m):
            return f"% [preprocessor: removed \\newenvironment{{{m.group(1)}}}]"

        text = re.sub(
            r"\\newenvironment\{([^}]*)\}\s*\{(.*?)\}\s*\{(.*?)\}",
            _strip_newenv,
            text,
            flags=re.DOTALL,
        )
        fixes.append(f"Removed {newenv_count} \\newenvironment definitions")

    # Convert theorem-like \begin{proof}...\end{proof} — strip env borders, keep content
    for env in ["proof", "theorem", "lemma", "corollary", "definition",
                "proposition", "example", "remark", "conjecture", "observation"]:
        if f"\\begin{{{env}}}" in text:
            # Markdown emphasis is not valid LaTeX input for Tylax: it emits
            # the stars as escaped literal characters. Use a LaTeX command
            # that the existing translation engines already handle.
            text = re.sub(
                rf"\\begin\{{{env}\}}(?:\[[^\]]*\])?\s*",
                rf"\n\\textbf{{{env.capitalize()}.}} ",
                text,
            )
            text = re.sub(
                rf"\\end\{{{env}\}}\s*",
                "\n",
                text,
            )
            fixes.append(f"Converted {{{env}}} environment borders")

    if fixes:
        return text, "; ".join(fixes)
    return text, None


def _fix_graphics_options(text: str) -> tuple[str, str | None]:
    """Simplify \\includegraphics options that Tylax can't handle.

    \\includegraphics[width=0.6\\textwidth]{file} → \\includegraphics{file}
    We keep the filename but strip formatting options.
    """
    old = text
    # Strip [options] from \includegraphics
    text = re.sub(
        r"\\includegraphics\*?\s*\[([^\]]*)\]\s*\{",
        r"\\includegraphics{",
        text,
    )

    # Handle \includegraphics without options (already fine)
    if text != old:
        return text, "Simplified \\includegraphics options (kept filename only)"
    return text, None


def _fix_vspace_hspace(text: str) -> tuple[str, str | None]:
    """Convert \\vspace and \\hspace to simpler forms.

    These are purely visual spacing — in a compat layer, we can simplify
    or remove them since Typst handles spacing differently.
    """
    fixes = 0

    # \vspace{...} → blank line (content is mostly spacing)
    # Only do this for simple length values, not \fill or \stretch
    def _vspace_repl(m):
        nonlocal fixes
        fixes += 1
        arg = m.group(1)
        if "fill" in arg or "stretch" in arg:
            return "\n#v(1fr)\n"
        return "\n#v(0.5em)\n"

    text = re.sub(r"\\vspace\*?\{([^}]*)\}", _vspace_repl, text)

    # \hspace{...} → just a space (or remove)
    def _hspace_repl(m):
        nonlocal fixes
        fixes += 1
        return " "

    text = re.sub(r"\\hspace\*?\{([^}]*)\}", _hspace_repl, text)

    # \hfill → #h(1fr)
    if "\\hfill" in text:
        text = text.replace("\\hfill", "#h(1fr)")
        fixes += text.count("#h(1fr)")

    if fixes > 0:
        return text, f"Simplified {fixes} vspace/hspace commands"
    return text, None


def _fix_setcounter_renew(text: str) -> tuple[str, str | None]:
    """Expand simple user macros and remove layout-only counter commands.

    The old line-based deletion removed *all* prose following a command when
    both appeared on one source line.  That was especially destructive for
    ``\\newcommand``: a common one-line definition plus its first use could
    erase the whole document.  Parse balanced argument groups and delete only
    the command itself.  Zero- and one-argument macros are expanded; more
    complex definitions are left intact for an engine or an explicit refusal.
    """
    old = text

    def read_group(source: str, pos: int, left: str = "{", right: str = "}"):
        while pos < len(source) and source[pos].isspace():
            pos += 1
        if pos >= len(source) or source[pos] != left:
            return None
        start = pos + 1
        depth = 1
        pos += 1
        while pos < len(source):
            ch = source[pos]
            if ch == "\\":
                pos += 2
                continue
            if ch == left:
                depth += 1
            elif ch == right:
                depth -= 1
                if depth == 0:
                    return source[start:pos], pos + 1
            pos += 1
        return None

    macros: list[tuple[str, int, str]] = []
    command_re = re.compile(r"\\(?:newcommand|renewcommand|providecommand)\*?")
    search_from = 0
    while match := command_re.search(text, search_from):
        cursor = match.end()
        name_group = read_group(text, cursor)
        if name_group:
            macro_name, cursor = name_group
            macro_name = macro_name.strip()
        else:
            name_match = re.match(r"\\[A-Za-z@]+", text[cursor:])
            if not name_match:
                search_from = match.end()
                continue
            macro_name = name_match.group(0)
            cursor += len(name_match.group(0))

        arity = 0
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if cursor < len(text) and text[cursor] == "[":
            arity_group = read_group(text, cursor, "[", "]")
            if not arity_group or not arity_group[0].strip().isdigit():
                search_from = match.end()
                continue
            arity = int(arity_group[0].strip())
            cursor = arity_group[1]
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
            # Optional default values need a fuller TeX parser; preserve them.
            if cursor < len(text) and text[cursor] == "[":
                search_from = match.end()
                continue

        body_group = read_group(text, cursor)
        if not body_group or arity > 1:
            search_from = match.end()
            continue
        body, end = body_group
        macros.append((macro_name, arity, body))
        text = text[:match.start()] + text[end:]
        search_from = match.start()

    def expand_macro_uses(source: str, name: str, arity: int, body: str) -> str:
        token_re = re.compile(re.escape(name) + r"(?![A-Za-z])")
        if arity == 0:
            return token_re.sub(lambda _: body, source)
        out: list[str] = []
        cursor = 0
        while match := token_re.search(source, cursor):
            arg_group = read_group(source, match.end())
            if not arg_group:
                out.append(source[cursor:match.end()])
                cursor = match.end()
                continue
            argument, end = arg_group
            out.append(source[cursor:match.start()])
            out.append(body.replace("#1", argument))
            cursor = end
        out.append(source[cursor:])
        return "".join(out)

    for _ in range(8):
        before = text
        for name, arity, body in macros:
            text = expand_macro_uses(text, name, arity, body)
        if text == before:
            break

    removed = len(macros)
    # Commands that affect LaTeX counters or theorem configuration have no
    # direct role in the translated source. Remove just their balanced args.
    arg_counts = {
        "setcounter": 2, "addtocounter": 2, "stepcounter": 1,
        "refstepcounter": 1, "newtheorem": 2, "newtheoremstyle": 9,
        "theoremstyle": 1,
    }
    command_re = re.compile(r"\\(" + "|".join(arg_counts) + r")\b")
    cursor = 0
    while match := command_re.search(text, cursor):
        pos = match.end()
        command = match.group(1)
        if command == "newtheorem" and pos < len(text) and text[pos] == "*":
            pos += 1
        for arg_index in range(arg_counts[command]):
            while pos < len(text) and text[pos].isspace():
                pos += 1
            # Syntax is {name}[shared-counter]{title}.
            if command == "newtheorem" and arg_index == 1 and pos < len(text) and text[pos] == "[":
                optional = read_group(text, pos, "[", "]")
                if optional:
                    pos = optional[1]
            group = read_group(text, pos)
            if not group:
                break
            _, pos = group
        if pos == match.end():
            cursor = match.end()
            continue
        text = text[:match.start()] + text[pos:]
        removed += 1
        cursor = match.start()

    if text != old:
        return text, f"Expanded {len(macros)} simple user macros and removed {removed - len(macros)} counter commands"
    return text, None


def _fix_document_front_matter(text: str) -> tuple[str, str | None]:
    """Keep common title, author, date, and abstract text visible in Typst."""
    old = text
    front_matter: list[str] = []
    counts = {"title": 0, "author": 0, "date": 0, "maketitle": 0}

    def collect(name: str, replacement):
        nonlocal text
        text, count = re.subn(
            rf"\\{name}\*?\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}",
            lambda m: front_matter.append(replacement(m.group(1))) or "",
            text,
        )
        counts[name] += count

    collect("title", lambda value: "\\section*{" + value + "}")
    collect("author", lambda value: "\\textit{" + value + "}\\\\")
    collect("date", lambda value: "\\textit{" + value + "}\\\\")
    if front_matter:
        block = "\n" + "\n".join(front_matter) + "\n"
        text, counts["maketitle"] = re.subn(r"\\maketitle\b", lambda _: block, text, count=1)
        if not counts["maketitle"]:
            text = re.sub(r"(\\begin\{document\})", r"\1" + block, text, count=1)
    else:
        text, counts["maketitle"] = re.subn(r"\\maketitle\b", "", text)
    text, abstract_start = re.subn(
        r"\\begin\{abstract\}\s*", r"\\textbf{Abstract.} ", text
    )
    text, abstract_end = re.subn(r"\\end\{abstract\}", r"\\par ", text)
    count = sum(counts.values()) + abstract_start + abstract_end
    if count:
        return text, f"Preserved {count} title-page and abstract constructs as visible content"
    return old, None


def _fix_custom_item_labels(text: str) -> tuple[str, str | None]:
    """Make explicit ``\\item[marker]`` labels visible in the item body.

    Pandoc's Typst writer currently turns custom-labelled enumerate items into
    ordinary bullets and drops the labels. Moving the label into bold text
    preserves the author's intended marker without depending on writer list
    numbering support.
    """
    text, count = re.subn(
        r"\\item\s*\[([^\]]+)\]",
        lambda match: r"\item \textbf{" + match.group(1).strip() + "} ",
        text,
    )
    if count:
        return text, f"Preserved {count} custom list item label(s) as visible text"
    return text, None


def _fix_href_commands(text: str) -> tuple[str, str | None]:
    """Convert \\href{url}{text} to Typst #link syntax BEFORE Tylax.

    Tylax translates \\href to something that creates <url> labels
    which fail in Typst. Converting to #link first avoids this.
    """
    fixes = 0

    def _replace_href(m):
        nonlocal fixes
        fixes += 1
        url = m.group(1)
        link_text = m.group(2)
        return f"#link(\"{url}\")[{link_text}]"

    # \href{url}{text}  (simple)
    text = re.sub(r'\\href\{([^}]+)\}\{([^}]+)\}', _replace_href, text)

    # \href{url}{text with \nested{commands}} (nested braces)
    # Use a simpler approach: just extract URL, keep text as-is
    def _replace_href_nested(m):
        nonlocal fixes
        fixes += 1
        url = m.group(1)
        rest = m.group(2)
        # Find matching closing brace for the text argument
        depth = 1
        i = 0
        result = []
        while i < len(rest) and depth > 0:
            if rest[i] == '{':
                depth += 1
            elif rest[i] == '}':
                depth -= 1
            if depth > 0:
                result.append(rest[i])
            i += 1
        link_text = ''.join(result)
        return f"#link(\"{url}\")[{link_text}]"

    if fixes == 0:
        # Try nested version
        text = re.sub(r'\\href\{([^}]+)\}\{(.+?)\}(?=\s|$|[.,;:!?)])', _replace_href_nested, text)

    if fixes > 0:
        return text, f"Converted {fixes} \\href to #link"
    return text, None


def _fix_cite_commands(text: str) -> tuple[str, str | None]:
    """Leave citation commands for the pipeline, but strip the bibliography.

    Tylax cannot translate the bibliography system, and pre-rewriting ``\\cite``
    does not help: it either mangles its own ``@key`` shorthand into a raw
    comment (`/* \\par@key */`) or escapes a substituted ``#cite`` as literal
    text.  Tylax does convert ``\\cite{key}`` itself into ``#cite(<key>)``, and
    the pipeline rewrites that in one place (`_post_process_typst`), so the
    command is left alone here and only the bibliography scaffolding is removed.
    """
    fixes = 0

    # Strip bibliography infrastructure; keep the citation commands themselves.
    for pattern in (r'\\bibliography\{[^}]*\}',
                    r'\\bibliographystyle\{[^}]*\}',
                    r'\\addbibresource\{[^}]*\}',
                    r'\\printbibliography\b'):
        text, count = re.subn(pattern, '', text)
        fixes += count

    # Strip thebibliography environment
    text = re.sub(r'\\begin\{thebibliography\}\{[^}]*\}.*?\\end\{thebibliography\}',
                  '', text, flags=re.DOTALL)

    if fixes > 0:
        return text, f"Converted {fixes} \\cite to @ref and stripped bibliography"
    return text, None


def _fix_verb_pipe_escape(text: str) -> tuple[str, str | None]:
    """Convert every ``\\verb<d>...<d>`` variant to ``\\texttt{...}``.

    Tylax leaves the delimiter behind in its output, so the construct is
    rewritten before the engine runs.  Each delimiter gets its own pass because
    one delimiter can appear literally inside another one's span.

    The replacement returns a plain string on purpose: the pattern for the `|`
    delimiter contains a group, so a template replacement would interpret the
    backslashes in ``\\texttt`` instead of emitting them.
    """
    fix_count = [0]

    for delim in ['|', '+', '!', '#', '$', '%', '&', '@', '^', '_', '~']:
        escaped = re.escape(delim)

        def repl(match, counter=fix_count):
            counter[0] += 1
            return "\\texttt{" + match.group(1) + "}"

        text = re.sub(rf"\\verb\*?{escaped}([^{escaped}]*){escaped}", repl, text)

    if fix_count[0] > 0:
        return text, f"Converted {fix_count[0]} \\verb to \\texttt"
    return text, None


def _fix_enumitem_options(text: str) -> tuple[str, str | None]:
    """Strip enumitem package options from itemize/enumerate.

    \\begin{itemize}[label=--]  → \\begin{itemize}
    \\begin{enumerate}[label=(\\roman*)] → \\begin{enumerate}
    """
    old = text
    text = re.sub(
        r"(\\begin\{(?:itemize|enumerate|description)\})\s*\[[^\]]*\]",
        r"\1",
        text,
    )
    if text != old:
        return text, "Stripped enumitem options from list environments"
    return text, None


def _fix_unicode_escaping(text: str) -> tuple[str, str | None]:
    """Fix incorrectly escaped Unicode characters.

    Agent sometimes produces \\uXXXX sequences from JSON, or
    malformed UTF-8 that shows up as escape sequences.
    """
    # Replace literal \uXXXX with actual Unicode if it appears
    old = text

    def _unescape(m):
        try:
            cp = int(m.group(1), 16)
            if cp < 0xD800 or cp > 0xDFFF:  # Skip surrogates
                return chr(cp)
        except (ValueError, OverflowError):
            pass
        return m.group(0)

    text = re.sub(r"\\u([0-9a-fA-F]{4})", _unescape, text)

    if text != old:
        return text, "Fixed Unicode escape sequences"
    return text, None


def _fix_bigl_bigr(text: str) -> tuple[str, str | None]:
    """Simplify \\Bigl, \\Bigr, \\bigl, \\bigr etc.

    Typst auto-sizes delimiters, so these size hints are unnecessary.
    Just remove them — the content inside parentheses/brackets stays.
    """
    old = text
    for cmd in ["Biggl", "Biggr", "biggl", "biggr",
                "Bigl", "Bigr", "bigl", "bigr",
                "big", "Big", "bigg", "Bigg"]:
        text = re.sub(rf"\\{cmd}\b", "", text)
    if text != old:
        return text, "Removed manual delimiter sizing (Typst auto-sizes)"
    return text, None


def _fix_tabbing_spaces(text: str) -> tuple[str, str | None]:
    """Replace \\quad and \\qquad in text mode with regular spaces.

    These are spacing commands that don't have meaning in Typst text mode.
    In math mode they're handled by the math translator.
    """
    # Only fix outside math mode — but this is complex to detect.
    # For simplicity, just reduce to single space.
    old = text
    text = re.sub(r"\\qquad\b", " ", text)
    text = re.sub(r"\\quad\b", " ", text)
    if text != old:
        return text, "Simplified \\quad/\\qquad to spaces"
    return text, None


def _fix_rule_command(text: str) -> tuple[str, str | None]:
    """Convert \\rule{w}{h} → #line or just remove.

    \\rule{6cm}{0.4pt} is a horizontal line, used for signature blocks.
    """
    old = text
    # \rule{width}{thickness} → horizontal line
    text = re.sub(r"\\rule\{([^}]*)\}\{([^}]*)\}", r"#line(length: \1)", text)
    if text != old:
        return text, "Converted \\rule to #line"
    return text, None


def _fix_text_commands_in_math(text: str) -> tuple[str, str | None]:
    """Fix \\text{} inside math mode — Tylax should handle but sometimes fails.

    \\text{EVI} in math mode requires special handling.
    We leave this to the translator engines, but pre-normalize.
    """
    # This is tricky to fix in preprocessing — leave to translators
    return text, None


def _fix_roman_math_operators(text: str) -> tuple[str, str | None]:
    """Use operator syntax for roman names applied to an argument.

    ``\\mathrm{Var}(X)`` denotes a named operator in common mathematical
    notation. Tylax can split the roman word into separate variables, while its
    ``\\operatorname`` path preserves the word and function application.
    """
    updated, count = re.subn(
        r"\\mathrm\{([A-Za-z]+)\}(?=\s*\()",
        lambda match: rf"\operatorname{{{match.group(1)}}}",
        text,
    )
    if count:
        return updated, f"Normalized {count} roman math operator name(s)"
    return text, None


# ============================================================================
# Text formatting that no engine delivers faithfully (task-5)
# ============================================================================
#
# Measured against the real binaries (Tylax / Pandoc / Typst), two formatting
# families reach the artifact *wrong while still
# compiling* -- the silent-corruption class the delivery invariants exist to
# catch:
#
#   * `\\uline{X}` -- Tylax drops the rule entirely (`An u word.`), so a
#     handwriting blank on an exam disappears.  `\\underline{X}` is the exact
#     same one-argument command and both engines render it `#underline[X]` and
#     project it back unchanged, so this rewrite is pure gain and idempotent.
#
#   * A font-shape *switch* inside its own group -- `{\\bfseries X}`,
#     `{\\itshape X}`, `{\\scshape X}` -- carries the shape to the closing
#     brace only as brace-scope, which Tylax discards (`\\bfseries` -> nothing).
#     The brace command (`\\textbf{X}`) means exactly the same thing and every
#     engine translates it, so the group is rewritten to the command form.  A
#     switch whose scope is NOT a self-contained group (a bare `\\bfseries`
#     running to the end of the environment) is left alone: its extent is only
#     defined by TeX grouping the layer cannot see, and guessing it would move
#     the author's content.  `\\slshape`/`\\rmfamily` are skipped too -- no
#     Typst shape command carries them faithfully.
#
# The size family (`{\\small X}`, `\\fontsize`, `\\Large`) is NOT rewritten
# here.  A relative size has no LaTeX brace-command equivalent the engines
# honour (probe2: `\\large{X}` and `{\\large X}` are both dropped by Tylax), and
# the only faithful Typst form -- `#text(size: ..)[X]` -- is stripped of its
# content by Tylax and dropped on projection by the reverse engine (see
# _typst_fmt_step1 and probeA), so no rewrite at this layer makes it both
# correct and byte-stable.  That family is left to the engine-selection gate in
# `typst_pipeline`, which at least surfaces the `\\fontsize` leak as a warning
# instead of shipping literal "1214" silently; the report lists it as a refused
# construct rather than papering over it with a form that fails the round trip.


_SHAPE_SWITCH_TO_COMMAND = {
    "bfseries": "textbf",
    "itshape": "emph",
    "scshape": "textsc",
    "sffamily": "textsf",
    "ttfamily": "texttt",
}

# Every style switch that scopes to a brace group.  `\par` written at the end
# of such a group is the paragraph break LaTeX inserts before the group closes
# (`{\small S\par}` is the canonical form a document writes), NOT visible
# content -- so it is stripped before the group is re-expressed, in every
# position, rather than per switch.
_STYLE_SWITCHES = (
    "tiny", "scriptsize", "footnotesize", "small", "normalsize",
    "large", "Large", "LARGE", "huge", "Huge",
    "bfseries", "itshape", "scshape", "sffamily", "ttfamily", "rmfamily",
    "centering", "raggedright", "raggedleft",
)

# A group that opens with a style switch, holds no interior braces, and closes
# with `\par` -- `{\bfseries B\par}` -- plus a trailing `\selectfont` after the
# `\fontsize{w}{baseline}` pair, whose `\selectfont` is a font selector, not
# content.
_STYLE_PAR_TAIL = re.compile(
    r"(\{\s*\\(?:" + "|".join(_STYLE_SWITCHES) + r")\b)([^{}]*?)\s*\\par\s*(\})"
)


def _fix_style_group_par(text: str) -> tuple[str, str | None]:
    """Strip a trailing `\\par` from inside a style-switch group.

    `{\\bfseries B\\par}`, `{\\small S\\par}`, `{\\centering C\\par}` are how a
    document actually closes a scoped switch: the `\\par` ends the paragraph
    the group is inside, and typesets nothing.  Left in the braces it defeats
    every handling of the switch -- the shape-switch alias and Pandoc's
    heading reader both break on it, and Tylax leaks a visible `\\par` into the
    artifact.  Dropping it makes the in-group-`\\par` spelling behave exactly
    like the plain `\\bfseries B` spelling everywhere, instead of per family.
    """
    fixes = 0

    def _replace(match: re.Match) -> str:
        nonlocal fixes
        fixes += 1
        return match.group(1) + match.group(2).rstrip() + match.group(3)

    new = _STYLE_PAR_TAIL.sub(_replace, text)
    if fixes:
        return new, f"Removed {fixes} trailing \\par from style groups"
    return text, None

# One `\\switch` at the head of a group, the group's whole body as one brace
# run with no interior braces, e.g. `{\\bfseries all bold now}`.
_SHAPE_GROUP = re.compile(
    r"\{\s*\\(" + "|".join(_SHAPE_SWITCH_TO_COMMAND) + r")\b\s*"
    r"([^{}]+?)\s*\}"
)


def _fix_shape_switch_groups(text: str) -> tuple[str, str | None]:
    """Rewrite `{\\bfseries X}` and friends to the command form `\\textbf{X}`.

    A font-shape switch scopes only to its enclosing group, and the closing
    brace of that group is the one thing Tylax does not carry: `\\bfseries` in
    a group renders as plain text.  The brace command form means the same and
    survives every engine and the reverse projection, so the formatting stops
    being silently dropped.
    """
    fixes = 0

    def _replace(match: re.Match) -> str:
        nonlocal fixes
        fixes += 1
        command = _SHAPE_SWITCH_TO_COMMAND[match.group(1)]
        return f"\\{command}{{{match.group(2)}}}"

    new = _SHAPE_GROUP.sub(_replace, text)
    if fixes:
        return new, f"Converted {fixes} font-shape switch group(s) to brace commands"
    return text, None


# `{\centering X}` is the switch form of the `center` environment.  The
# environment is what both engines translate (to Typst `#align(center)[..]`)
# and what the reverse projection gives back, so the switch is re-expressed as
# the environment rather than dropped with a warning.
_CENTERING_GROUP = re.compile(r"\{\s*\\centering\b\s*([^{}]+?)\s*\}")

# A list item is the one position where the environment does not survive: the
# list path re-emits the item body through Pandoc, which turns the centered
# block into a plain `#block[..]` and loses the alignment on the way back.  The
# switch is left alone there so the delivery still warns instead of claiming a
# centering it cannot keep.
_LIST_ENVIRONMENT = re.compile(r"\\begin\{(itemize|enumerate|description)\}")


def _fix_centering_groups(text: str) -> tuple[str, str | None]:
    """Rewrite `{\\centering X}` to the `center` environment.

    A centering switch scopes to its group, and no engine carries that scope:
    the text arrived at the artifact uncentered.  The environment means the same
    thing, renders as `#align(center)[..]`, and projects back to `center`, so the
    alignment survives the round trip instead of being silently dropped.
    """
    if _LIST_ENVIRONMENT.search(text):
        return text, None
    fixes = 0

    def _replace(match: re.Match) -> str:
        nonlocal fixes
        fixes += 1
        return f"\\begin{{center}}\n{match.group(1)}\n\\end{{center}}"

    new = _CENTERING_GROUP.sub(_replace, text)
    if fixes:
        return new, f"Converted {fixes} centering switch group(s) to the center environment"
    return text, None


def _fix_uline_command(text: str) -> tuple[str, str | None]:
    """Rewrite `\\uline{...}` to `\\underline{...}`.

    Both are one-argument "put a rule under this text" commands; `\\uline` comes
    from the `ulem` package and Tylax simply drops it, losing the blank line a
    student is meant to write on.  `\\underline` is what both engines translate
    (to Typst `#underline[..]`) and project back unchanged.
    """
    if "\\uline" not in text:
        return text, None
    # A callable replacement, not a template: `\\underline` in a template is
    # parsed as the escape `\u`, which `re` refuses, and `preprocess` swallows
    # the error -- the rule would then quietly never fire.
    new, count = re.subn(r"\\uline(?![a-zA-Z])", lambda _m: "\\underline", text)
    if count:
        return new, f"Converted {count} \\uline to \\underline"
    return text, None


# ============================================================================
# Preprocessing pipeline
# ============================================================================

FIX_FUNCTIONS = [
    ("double_escaping", _fix_double_escaping),
    ("unicode_escaping", _fix_unicode_escaping),
    ("stray_backslashes", _fix_stray_backslashes),
    ("href_commands", _fix_href_commands),
    ("cite_commands", _fix_cite_commands),
    ("roman_math_operators", _fix_roman_math_operators),
    ("verb_pipe_escape", _fix_verb_pipe_escape),
    ("verbatim_commands", _fix_verbatim_commands),
    ("textbackslash_in_tt", _fix_textbackslash_in_tt),
    ("math_delimiters", _fix_math_delimiters),
    ("environments", _fix_environments),
    ("custom_item_labels", _fix_custom_item_labels),
    ("enumitem_options", _fix_enumitem_options),
    ("graphics_options", _fix_graphics_options),
    ("vspace_hspace", _fix_vspace_hspace),
    ("document_front_matter", _fix_document_front_matter),
    ("setcounter_renew", _fix_setcounter_renew),
    ("bigl_bigr", _fix_bigl_bigr),
    ("style_group_par", _fix_style_group_par),
    ("uline_command", _fix_uline_command),
    ("shape_switch_groups", _fix_shape_switch_groups),
    ("centering_groups", _fix_centering_groups),
    ("unmatched_braces", _fix_unmatched_braces),
    ("tabbing_spaces", _fix_tabbing_spaces),
    ("rule_command", _fix_rule_command),
]


def preprocess(latex: str, verbose: bool = False) -> PreprocessResult:
    """Apply all preprocessing fixes to agent-generated LaTeX.

    Args:
        latex: Raw LaTeX content from agent output
        verbose: If True, print each fix applied

    Returns:
        PreprocessResult with cleaned content and list of fixes
    """
    text = latex
    all_fixes = []

    for fix_name, fix_fn in FIX_FUNCTIONS:
        try:
            text, fix_desc = fix_fn(text)
            if fix_desc:
                all_fixes.append(fix_desc)
                if verbose:
                    print(f"  [preprocess] {fix_name}: {fix_desc}")
        except Exception as e:
            if verbose:
                print(f"  [preprocess] {fix_name}: ERROR — {e}")

    # Final cleanup
    text = re.sub(r"\n{3,}", "\n\n", text)  # Collapse blank lines
    text = text.strip()

    return PreprocessResult(content=text, fixes_applied=all_fixes)
