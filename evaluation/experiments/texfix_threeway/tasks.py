"""12 generation tasks for the three-way agent experiment.

Each task = natural-language description + a checklist of objectively
detectable structures. The checklist is dual-format: a LaTeX regex (for
bare-LaTeX output) and a Typst regex (for bare-Typst / compat-Typst output).
"""

TASKS = [
    {
        "id": "T1",
        "name": "academic structure",
        "description": (
            "Write a short academic document with a title, an author, a date, "
            "an abstract, and 3 sections (Introduction, Methodology, Conclusion), "
            "each section containing a short body paragraph."
        ),
        "checklist": [
            {"key": "title", "label": "title block", "latex": r"\\title\{", "typst": r"#set document\(|title:"},
            {"key": "abstract", "label": "abstract", "latex": r"(?i)(?:\\begin\{abstract\}|abstract)", "typst": r"(?i)abstract"},
            {"key": "headings", "label": ">=3 headings", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 3},
        ],
    },
    {
        "id": "T2",
        "name": "text styles",
        "description": (
            "Write a short document demonstrating three text styles: bold, italic, "
            "and monospace. Use each style at least twice in the body text."
        ),
        "checklist": [
            {"key": "bold", "label": "bold", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*", "min": 2},
            {"key": "italic", "label": "italic", "latex": r"\\textit\{|\\emph\{", "typst": r"_[^_\s][^_]*_", "min": 2},
            {"key": "mono", "label": "monospace", "latex": r"\\texttt\{", "typst": r"`[^`]+`", "min": 2},
        ],
    },
    {
        "id": "T3",
        "name": "hyperlinks",
        "description": (
            "Write a document with 2 sections whose body text contains three kinds "
            "of links: a plain URL, a mailto link, and a hyperlink with custom text."
        ),
        "checklist": [
            {"key": "link", "label": ">=3 links", "latex": r"\\href\{|\\url\{", "typst": r"#link\(", "min": 3},
            {"key": "mailto", "label": "mailto", "latex": r"mailto:", "typst": r"mailto:"},
            {"key": "headings", "label": "2 sections", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 2},
        ],
    },
    {
        "id": "T4",
        "name": "math and equation",
        "description": (
            "Write a document with 2 sections containing inline math (a fraction "
            "and a Greek letter), a numbered equation with a label, and a "
            "cross-reference to that equation in the body text."
        ),
        "checklist": [
            {"key": "inline_math", "label": "inline math", "latex": r"\$[^\$\n]+\$", "typst": r"\$[^\$\n]+\$"},
            {"key": "equation", "label": "numbered equation", "latex": r"\\begin\{equation\}", "typst": r"(?m)^\s*\$\$|\$\s*$|<[a-zA-Z0-9:_-]+>", },
            {"key": "label", "label": "label", "latex": r"\\label\{", "typst": r"<[a-zA-Z0-9:_-]+>"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\ref\{|\\eqref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "T5",
        "name": "table",
        "description": (
            "Write a document containing a table with 3 columns including a header "
            "row, a caption, a label, and a cross-reference to the table in the "
            "body text."
        ),
        "checklist": [
            {"key": "table", "label": "table", "latex": r"\\begin\{tabular\}", "typst": r"table\("},
            {"key": "header", "label": "header row", "latex": r"\\hline|\\textbf", "typst": r"\*[^*]+\*|table\.header"},
            {"key": "caption", "label": "caption", "latex": r"\\caption\{", "typst": r"caption:"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\label\{.*\\ref\{|\\ref\{", "typst": r"<[a-zA-Z0-9:_-]+>|@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "T6",
        "name": "figure",
        "description": (
            "Write a document containing a figure (a placeholder box) with a "
            "caption and a label, plus a body-text reference to it using the word "
            "'Figure'."
        ),
        "checklist": [
            {"key": "figure", "label": "figure", "latex": r"\\begin\{figure\}", "typst": r"#figure\("},
            {"key": "caption", "label": "caption", "latex": r"\\caption\{", "typst": r"caption:"},
            {"key": "label", "label": "label", "latex": r"\\label\{", "typst": r"<[a-zA-Z0-9:_-]+>"},
            {"key": "ref", "label": "Figure ref", "latex": r"\\ref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "T7",
        "name": "nested lists",
        "description": (
            "Write a document containing a bullet list with at least one nested "
            "sub-list, plus a numbered (enumerate) list."
        ),
        "checklist": [
            {"key": "itemize", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "nested", "label": "nested sub-list", "latex": r"\\begin\{itemize\}[\s\S]*\\begin\{itemize\}", "typst": r"(?m)^[ \t]+- "},
            {"key": "enumerate", "label": "numbered list", "latex": r"\\begin\{enumerate\}", "typst": r"(?m)^[ \t]*\+ "},
        ],
    },
    {
        "id": "T8",
        "name": "citations",
        "description": (
            "Write a short commentary with 3 bibliographic citations and a "
            "reference list at the end."
        ),
        "checklist": [
            {"key": "cite", "label": ">=3 citations", "latex": r"\\cite\{", "typst": r"@[a-zA-Z0-9:_-]+", "min": 3},
            {"key": "bib", "label": "reference list", "latex": r"\\bibitem|thebibliography|\\begin\{thebibliography\}", "typst": r"(?i)reference"},
        ],
    },
    {
        "id": "T9",
        "name": "nested emphasis",
        "description": (
            "Write a paragraph demonstrating nested emphasis: emphasis inside "
            "emphasis, showing how the inner emphasis differs from the outer."
        ),
        "checklist": [
            {"key": "emph", "label": "emphasis", "latex": r"\\emph\{", "typst": r"_[^_\s][^_]*_", "min": 2},
            {"key": "nested", "label": "nested emphasis", "latex": r"\\emph\{[^}]*\\emph\{", "typst": r"_[^_]*_[^_]*_[^_]*_"},
        ],
    },
    {
        "id": "T10",
        "name": "heading levels + smallcaps",
        "description": (
            "Write a document with a 3-level heading hierarchy (section, "
            "subsection, subsubsection) and some small-caps text."
        ),
        "checklist": [
            {"key": "sec", "label": "section", "latex": r"\\section\{", "typst": r"(?m)^= "},
            {"key": "subsec", "label": "subsection", "latex": r"\\subsection\{", "typst": r"(?m)^== "},
            {"key": "subsubsec", "label": "subsubsection", "latex": r"\\subsubsection\{", "typst": r"(?m)^=== "},
            {"key": "smallcaps", "label": "small-caps", "latex": r"\\textsc\{|\\scshape", "typst": r"smallcaps|#smallcaps"},
        ],
    },
    {
        "id": "T11",
        "name": "memo",
        "description": (
            "Write a short memo with a title, 2 sections, a bullet list, a "
            "hyperlink, and some bold emphasis."
        ),
        "checklist": [
            {"key": "title", "label": "title", "latex": r"\\title\{|\\section\{", "typst": r"(?m)(?:^=|#set document\()"},
            {"key": "headings", "label": "2 sections", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 2},
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^- "},
            {"key": "link", "label": "hyperlink", "latex": r"\\href\{|\\url\{", "typst": r"#link\("},
            {"key": "bold", "label": "bold", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*"},
        ],
    },
    {
        "id": "T12",
        "name": "mini paper",
        "description": (
            "Write a mini paper with a title, author, abstract, and 3 sections: "
            "one containing a table, one containing a figure, plus inline math and "
            "a cross-reference."
        ),
        "checklist": [
            {"key": "title", "label": "title+author", "latex": r"\\title\{", "typst": r"#set document\(|title:"},
            {"key": "abstract", "label": "abstract", "latex": r"(?i)abstract", "typst": r"(?i)abstract"},
            {"key": "headings", "label": ">=3 headings", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 3},
            {"key": "table", "label": "table", "latex": r"\\begin\{tabular\}", "typst": r"table\("},
            {"key": "figure", "label": "figure", "latex": r"\\begin\{figure\}", "typst": r"#figure\("},
            {"key": "math", "label": "inline math", "latex": r"\$[^\$\n]+\$", "typst": r"\$[^\$\n]+\$"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\ref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "T13",
        "name": "footnotes",
        "description": (
            "Write a short document with a body paragraph that contains at least "
            "two footnotes."
        ),
        "checklist": [
            {"key": "footnote", "label": ">=2 footnotes", "latex": r"\\footnote\{", "typst": r"#footnote\[", "min": 2},
        ],
    },
    {
        "id": "T14",
        "name": "block quote",
        "description": (
            "Write a document containing a block quote: a quotation followed by "
            "the name of the person who said it."
        ),
        "checklist": [
            {"key": "quote", "label": "block quote", "latex": r"\\begin\{quote\}", "typst": r"#quote\("},
        ],
    },
    {
        "id": "T15",
        "name": "inline code",
        "description": (
            "Write a document demonstrating inline code (verbatim) fragments "
            "inside prose, using at least two monospace/code spans."
        ),
        "checklist": [
            {"key": "code", "label": ">=2 code spans", "latex": r"\\texttt\{|\\verb", "typst": r"`[^`]+`", "min": 2},
        ],
    },
    {
        "id": "T16",
        "name": "centered block",
        "description": (
            "Write a document with a short centered block of text (for example, "
            "a centered title line or dedication)."
        ),
        "checklist": [
            {"key": "center", "label": "centered text", "latex": r"\\begin\{center\}", "typst": r"#align\(center\)"},
        ],
    },
    {
        "id": "T17",
        "name": "bold-italic nesting",
        "description": (
            "Write a document with a sentence where italic text is nested inside "
            "bold text (bold wrapping italic)."
        ),
        "checklist": [
            {"key": "bolditalic", "label": "bold+italic nesting", "latex": r"\\textbf\{[^}]*\\textit\{", "typst": r"\*[^*]*_[^_]*_[^_]*\*"},
        ],
    },
    {
        "id": "T18",
        "name": "definition list",
        "description": (
            "Write a document with a bullet list of three terms and their "
            "definitions, where each term is in bold followed by a colon."
        ),
        "checklist": [
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}|\\begin\{description\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "bold", "label": ">=3 bold terms", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*", "min": 3},
        ],
    },
    {
        "id": "T19",
        "name": "multi-feature integration",
        "description": (
            "Write a document with 2 sections, a centered heading, at least one "
            "footnote, and some inline math in the body."
        ),
        "checklist": [
            {"key": "headings", "label": ">=2 headings", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 2},
            {"key": "center", "label": "centered text", "latex": r"\\begin\{center\}", "typst": r"#align\(center\)"},
            {"key": "footnote", "label": "footnote", "latex": r"\\footnote\{", "typst": r"#footnote\["},
            {"key": "math", "label": "inline math", "latex": r"\$[^\$\n]+\$", "typst": r"\$[^\$\n]+\$"},
        ],
    },
    {
        "id": "T20",
        "name": "composite document",
        "description": (
            "Write a document with a heading, a block quote, a bullet list, and "
            "an inline code span."
        ),
        "checklist": [
            {"key": "heading", "label": "heading", "latex": r"\\section\{", "typst": r"(?m)^="},
            {"key": "quote", "label": "block quote", "latex": r"\\begin\{quote\}", "typst": r"#quote\("},
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "code", "label": "inline code", "latex": r"\\texttt\{|\\verb", "typst": r"`[^`]+`"},
        ],
    },
]


def checklist_for(task, fmt: str) -> list:
    """Return checklist items with the regex resolved for the given format."""
    key = "typst" if fmt == "typst" else "latex"
    items = []
    for c in task["checklist"]:
        rx = c.get(key)
        if not rx:
            continue
        items.append({
            "key": c["key"],
            "label": c["label"],
            "regex": rx,
            "min": c.get("min", 1),
        })
    return items


if __name__ == "__main__":
    for t in TASKS:
        print(f"{t['id']}  {t['name']}: {len(t['checklist'])} checklist items")
