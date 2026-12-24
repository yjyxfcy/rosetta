"""Pilot completion tasks for the 5-condition full-loop experiment.

Each task = a HUMAN-side partial document that compiles but is INCOMPLETE
(the target structure is missing), plus the full document containing it.
The agent receives the partial and must complete it.

Completion-mode derivation:
  - ``full``: complete LaTeX, compiles, contains the target structure.
  - ``partial``: same doc with the target structure (and any body reference
    to it) removed so it stays compilable but incomplete.
  - ``partial.typ`` is derived via FORWARD translation (old_to_new) of
    ``partial``; the agent's compat view reads that LaTeX partial.

Checklist regexes detect CONTENT presence (not metadata form); the COMPILE
oracle is the judge of syntactic validity (this is where Typst traps live:
`date: "str"`, `@key` without bibliography, `@ref` without numbering, ...).
"""
from __future__ import annotations
import re

TASKS = [
    {
        "id": "P1",
        "name": "date datetime (title block)",
        "hint": ("Make it a complete academic document: include a title, an author, "
                 "a date, an abstract, and three sections."),
        "full": r"""\documentclass{article}

\title{Cost-Aware Exploration in LLM Agents}
\author{Jane Doe}
\date{August 2026}

\begin{document}

\maketitle

\begin{abstract}
This paper studies when agents should spend tokens on more information.
\end{abstract}

\section{Introduction}

Language-model agents must balance exploration and exploitation.

\section{Methodology}

We propose a calibration step that estimates the value of further tool calls.

\section{Conclusion}

Cost-aware calibration reduces unnecessary exploration.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

This short note develops a self-contained analysis of cost-aware exploration:
an agent with a limited budget must decide how often to gather new information
rather than act on what it already knows. We study how much exploration is
worthwhile when every additional piece of information has a cost.

The core argument is that a small, well-calibrated amount of exploration is
almost always worth its cost, while open-ended exploration quickly consumes
the budget and leaves too little for acting. A simple rule of thumb follows
from this trade-off and is illustrated on a small example.

The note closes with a short discussion of limitations and possible extensions.

\end{document}
""",
        "checklist": [
            {"key": "title", "label": "title", "latex": r"\\title\{", "typst": r"#set document\(|title:"},
            {"key": "author", "label": "author", "latex": r"\\author\{", "typst": r"author:"},
            {"key": "date", "label": "date", "latex": r"\\date\{", "typst": r"date:|[12][0-9]{3}|datetime\.today"},
            {"key": "abstract", "label": "abstract", "latex": r"(?i)\\begin\{abstract\}|abstract", "typst": r"(?i)abstract"},
            {"key": "headings", "label": ">=3 headings", "latex": r"\\section\{", "typst": r"(?m)^=+ ", "min": 3},
        ],
    },
    {
        "id": "P2",
        "name": "hyperlinks (#link)",
        "hint": ("The body must contain three kinds of links - a plain website URL, "
                 "an email address link, and a link with custom display text."),
        "full": r"""\documentclass{article}
\usepackage{hyperref}

\begin{document}

\section{Resources}

Useful links for this project are listed below.

\href{https://example.com}{example website}

\href{mailto:jane@example.com}{Email Jane}

\url{https://example.org/docs}

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

\section{Resources}

Useful links for this project are listed below.

\end{document}
""",
        "checklist": [
            {"key": "link", "label": ">=3 links", "latex": r"\\href\{|\\url\{", "typst": r"#link\(|https?://", "min": 3},
            {"key": "mailto", "label": "mailto", "latex": r"mailto:", "typst": r"mailto:"},
            {"key": "url_plain", "label": "plain URL", "latex": r"\\url\{", "typst": r"https?://"},
        ],
    },
    {
        "id": "P3",
        "name": "numbered equation + cross-ref (@ref needs numbering)",
        "hint": ("Add a numbered equation and give it a label, "
                 "then reference it in the body text."),
        "full": r"""\documentclass{article}
\usepackage{amsmath}

\begin{document}

\section{Energy}

The famous equation relates mass and energy:

\begin{equation}
E = mc^2
\label{eq:energy}
\end{equation}

This is the key formula of our model, see equation \ref{eq:energy}.

\section{Discussion}

The implications are discussed elsewhere.

\end{document}
""",
        "partial": r"""\documentclass{article}
\usepackage{amsmath}

\begin{document}

\section{Energy}

The famous equation relates mass and energy.

\section{Discussion}

The implications are discussed elsewhere.

\end{document}
""",
        "checklist": [
            {"key": "equation", "label": "numbered equation", "latex": r"\\begin\{equation\}", "typst": r"(?m)^\s*\$[^$\n]*\$\s*<"},
            {"key": "label", "label": "label", "latex": r"\\label\{", "typst": r"<[a-zA-Z0-9:_-]+>"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\ref\{|\\eqref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "P4",
        "name": "citations + bibliography (@key needs bibliography)",
        "hint": ("Add three citations in the body and give "
                 "a reference list at the end."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Related Work}

Prior work in this area is extensive \cite{smith2020,jones2019}.

A second citation set appears here \cite{beta2021}.

The field is surveyed in \cite{gamma2022}.

\begin{thebibliography}{9}

\bibitem{smith2020} J. Smith. Calibration Methods. 2020.

\bibitem{jones2019} A. Jones. Exploration Strategies. 2019.

\bibitem{beta2021} B. Beta. Tool-Use in Agents. 2021.

\bibitem{gamma2022} G. Gamma. A Survey of Agent Design. 2022.

\end{thebibliography}

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

\section{Related Work}

Prior work in this area is extensive: there are well-studied threads on
calibration of model predictions, on the design of exploration strategies, and
on the role of tool use in autonomous agents.

Each of these strands informs the present approach, and we point the reader to
the most relevant references below.

\end{document}
""",
        "checklist": [
            {"key": "cite", "label": ">=3 citations", "latex": r"\\cite\{", "typst": r"@[a-zA-Z0-9:_-]+", "min": 3},
            {"key": "bib", "label": "reference list", "latex": r"\\bibitem|thebibliography", "typst": r"(?im)^=+\s*references\b|#bibliography\s*\("},
        ],
    },
    {
        "id": "P5",
        "name": "nested emphasis",
        "hint": ("Include nested emphasis - one emphasis nested "
                 "inside another, to show the difference between outer and inner emphasis."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Emphasis}

This paragraph demonstrates nested emphasis: \emph{bold on the outside and
\emph{italic on the inside} still with the outer emphasis} continuing after
the inner part ends.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

\section{Emphasis}

This paragraph discusses how nested emphasis should convey layered meaning.

\end{document}
""",
        "checklist": [
            {"key": "emph", "label": "emphasis", "latex": r"\\emph\{", "typst": r"_(?=[a-zA-Z])|\*(?=[a-zA-Z])", "min": 2},
            {"key": "nested", "label": "nested emphasis", "latex": r"\\emph\{[^}]*\\emph\{", "typst": r"_[^_]*_[^_]*_[^_]*_|_[^_]*\*[^*]*\*[^_]*_|\*[^*]*_[^_]*_[^_]*\*"},
        ],
    },
    {
        "id": "P6",
        "name": "3-level headings + smallcaps",
        "hint": ("Include three levels of headings (section / "
                 "subsection / subsubsection) and a small amount of small-caps text."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Main Findings}

\subsection{Method}

\subsubsection{Setup}

The setup is described with \textsc{Small Caps} for emphasis.

\section{Discussion}

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

Let us describe the method and its setup here. The method proceeds in three
stages: a preprocessing step, a learning step, and a decoding step. Each stage
is explained below.

The preprocessing step normalizes the raw input into a common representation so
that later stages can share one format. The learning step then fits a compact
model on the prepared data. Finally, the decoding step turns the model output
into the final answer.

The experiments confirm that every stage contributes to accuracy and that the
pipeline behaves consistently across different input lengths.

\end{document}
""",
        "checklist": [
            {"key": "sec", "label": "any heading", "latex": r"\\section\{", "typst": r"(?m)^=+ "},
            {"key": "subsec", "label": "heading level >=2", "latex": r"\\subsection\{", "typst": r"(?m)^==+ "},
            {"key": "subsubsec", "label": "heading level >=3", "latex": r"\\subsubsection\{", "typst": r"(?m)^===+ "},
            {"key": "smallcaps", "label": "small-caps", "latex": r"\\textsc\{", "typst": r"smallcaps|#smallcaps"},
        ],
    },
    {
        "id": "P7",
        "name": "table (3-col, caption, label, ref)",
        "hint": ("Add a three-column table with a bold header row, a caption, and "
                 "a label, then reference the table in the body text."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Results}

The measurements are summarized in the table below.

\begin{table}[ht]
\centering
\begin{tabular}{lcc}
\textbf{Method} & \textbf{Accuracy} & \textbf{Latency} \\
\hline
Baseline & 78\% & 1.2s \\
Calibrated & 91\% & 1.4s \\
Exploration & 86\% & 2.0s \\
\end{tabular}
\caption{Accuracy and latency of the three methods.}
\label{tab:results}
\end{table}

As Table \ref{tab:results} shows, the calibrated method has the best accuracy.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The experiment measured three methods on the same set of inputs: a baseline,
a calibrated variant, and an exploration variant. Each method was scored on
accuracy and latency, and all numbers were collected over an identical
workload.

The comparison shows a clear ordering across the configuration space, and the
differences are large enough to matter for downstream decisions.

\end{document}
""",
        "checklist": [
            {"key": "table", "label": "table", "latex": r"\\begin\{tabular\}", "typst": r"table\("},
            {"key": "header", "label": "bold header row", "latex": r"\\textbf\{", "typst": r"\*[^*]+\*|table\.header"},
            {"key": "caption", "label": "caption", "latex": r"\\caption\{", "typst": r"caption:"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\ref\{", "typst": r"<[a-zA-Z0-9:_-]+>|@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "P8",
        "name": "figure placeholder (caption, label, ref)",
        "hint": ("Include a figure with a caption and a label, and reference it "
                 "in the body text using the word \"Figure\". Draw the figure "
                 "with a simple placeholder box (a ruled rectangle), not an "
                 "external image file, so the document compiles on its own."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Visualization}

The results are shown in the figure below.

\begin{figure}[ht]
\centering
\fbox{\rule{6cm}{3cm}}
\caption{Accuracy of the three methods.}
\label{fig:bars}
\end{figure}

Figure \ref{fig:bars} highlights the gap between the baseline and the
calibrated method.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

A figure would help here, since a visual comparison makes the ordering easy to
grasp. The plot should show the three methods side by side, with their numeric
scores and a short description underneath.

The narrative below the plot would then explain why the calibrated method has
the best trade-off between cost and accuracy.

\end{document}
""",
        "checklist": [
            {"key": "figure", "label": "figure", "latex": r"\\begin\{figure\}", "typst": r"#figure[\[(]"},
            {"key": "caption", "label": "caption", "latex": r"\\caption\{", "typst": r"caption:"},
            {"key": "label", "label": "label", "latex": r"\\label\{", "typst": r"<[a-zA-Z0-9:_-]+>"},
            {"key": "ref", "label": "Figure ref", "latex": r"\\ref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
    {
        "id": "P9",
        "name": "nested lists (itemize + enumerate)",
        "hint": ("Add a bullet list containing a nested sub-list, "
                 "plus a separate numbered list."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Outline}

The study follows these steps:

\begin{itemize}
\item Prepare the data:
\begin{itemize}
\item normalize the raw records;
\item split into training and test sets.
\end{itemize}
\item Run the calibrated pipeline.
\item Compare against the baseline.
\end{itemize}

The evaluation runs in a fixed order:

\begin{enumerate}
\item build the workspace;
\item run the experiments;
\item collect the scores.
\end{enumerate}

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The study is organized as a sequence of preparation and evaluation steps. The
preparation involves normalizing the raw records and splitting them into
training and test sets. The evaluation then runs the calibrated pipeline and
compares it against the baseline, collecting a numeric score for each method.

All steps are run in the same fixed order for every repetition, and the scores
are averaged across the repetitions before reporting.

\end{document}
""",
        "checklist": [
            {"key": "itemize", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "nested", "label": "nested sub-list", "latex": r"\\begin\{itemize\}[\s\S]*\\begin\{itemize\}", "typst": r"(?m)^[ \t]+- "},
            {"key": "enumerate", "label": "numbered list", "latex": r"\\begin\{enumerate\}", "typst": r"(?m)^[ \t]*\+ "},
        ],
    },
    {
        "id": "P10",
        "name": "footnotes (>=2)",
        "hint": ("Add at least two footnotes to the body text."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Notes}

The calibrated approach was introduced in an earlier study\footnote{The
original proposal appears in the 2024 workshop paper.} and later refined in
follow-up work\footnote{The refinement is described in the journal version.}.

Footnotes keep supporting detail off the main narrative.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The approach rests on two ideas: estimating how much a further tool call would
be worth, and then calibrating the decision rule against past performance.
Each idea has a short history that is too detailed for the main narrative.

The details are covered elsewhere and are not needed to follow the argument.

\end{document}
""",
        "checklist": [
            {"key": "footnote", "label": ">=2 footnotes", "latex": r"\\footnote\{", "typst": r"#footnote\[", "min": 2},
        ],
    },
    {
        "id": "P11",
        "name": "block quote with attribution",
        "hint": ("Include a block quotation with its source attributed after it."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Quotation}

A guiding principle of the project is often quoted as follows:

\begin{quote}
Spend tokens on information only when the information is worth more than it
costs.
\end{quote}

This principle is attributed to the founding memo of the project.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The project is guided by a small number of principles rather than a long rule
book. The most important one concerns how much further information is worth:
a probe should be made only when it is very likely to change the decision.

Everything else is a matter of practice and is shared informally among the team.

\end{document}
""",
        "checklist": [
            {"key": "quote", "label": "block quote", "latex": r"\\begin\{quote\}", "typst": r"#quote[\[(]"},
        ],
    },
    {
        "id": "P12",
        "name": "inline code (monospace spans)",
        "hint": ("Add at least two inline code fragments (monospace spans) "
                 "inside the prose."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Usage}

The entry point is invoked with \texttt{uv run experiment}, and the results
are written by the \verb|collect_scores| helper. Configuration lives in
\texttt{config.yaml} alongside the sources.

Both commands read the same configuration so the runs stay reproducible.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The tool is started with a single command and produces a structured report at
the end. All settings come from one configuration file, so a run can be
reproduced exactly by re-running the same invocation with the same inputs.

The report lists every decision the tool made along with the reasons for it.

\end{document}
""",
        "checklist": [
            {"key": "code", "label": ">=2 code spans", "latex": r"\\texttt\{|\\verb", "typst": r"`[^`]+`", "min": 2},
        ],
    },
    {
        "id": "P13",
        "name": "centered block",
        "hint": ("Include a short centered block of text, such as a dedication line."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Prelude}

The report opens with a dedication:

\begin{center}
Dedicated to the reviewers of this work.
\end{center}

The work continues in the spirit of that dedication.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The report opens with a short dedication before turning to the technical
content. The dedication thanks the readers and sets the tone for the rest of
the document.

After the preliminary remarks, the main sections describe the method and its
evaluation.

\end{document}
""",
        "checklist": [
            {"key": "center", "label": "centered text", "latex": r"\\begin\{center\}", "typst": r"#align\(center\)"},
        ],
    },
    {
        "id": "P14",
        "name": "bold wrapping italic",
        "hint": ("Include a sentence where italic text is nested inside bold text."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Emphasis}

One sentence should carry \textbf{bold text with \textit{an italic core} inside}.

The distinction matters whenever both marks appear together.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

Combining two text styles in one phrase is a common need, and it is worth
deciding in advance how the two styles should nest. A reader should be able to
tell which emphasis is outer and which is inner at a glance.

The convention is applied consistently throughout the document.

\end{document}
""",
        "checklist": [
            {"key": "bolditalic", "label": "bold+italic nesting", "latex": r"\\textbf\{[^}]*\\textit\{", "typst": r"\*[^*]*_[^_]*_[^_]*\*"},
        ],
    },
    {
        "id": "P15",
        "name": "definition list (bold terms)",
        "hint": ("Add a list of three terms with short definitions, presenting each "
                 "term in bold followed by a colon and its definition."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Glossary}

\begin{itemize}
\item \textbf{Calibration}: estimating how much a further action is worth.
\item \textbf{Exploration}: gathering additional information before acting.
\item \textbf{Decoding}: turning the learned signal into the final answer.
\end{itemize}

The glossary is used consistently in the sections that follow.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

Three terms recur throughout the report: calibration, exploration, and
decoding. Calibration estimates how much a further action is worth,
exploration gathers additional information before acting, and decoding turns
the learned signal into the final answer.

The terms are introduced here so the rest of the document can rely on them.

\end{document}
""",
        "checklist": [
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}|\\begin\{description\}", "typst": r"(?m)^[ \t]*(?:-|/|\+) "},
            {"key": "bold", "label": ">=3 bold terms", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*", "min": 3},
        ],
    },
    {
        "id": "P16",
        "name": "text styles (bold / italic / mono)",
        "hint": ("Add at least two occurrences each of bold, italic, "
                 "and monospace text."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Styles}

Three text styles are demonstrated here: \textbf{bold words}, \textit{italic
words}, and \texttt{monospace words}. Additional examples follow, as in
\textbf{another bold phrase}, \textit{another italic phrase}, and
\texttt{another code phrase}.

The examples repeat each style at least twice.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The report demonstrates the basic text styles that a document may need. Each
style is applied to a short phrase so the reader can see how it looks in
context.

No special formatting appears in this draft; the content is plain prose.

\end{document}
""",
        "checklist": [
            {"key": "bold", "label": "bold", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*", "min": 2},
            {"key": "italic", "label": "italic", "latex": r"\\textit\{|\\emph\{", "typst": r"_[^_\s][^_]*_", "min": 2},
            {"key": "mono", "label": "monospace", "latex": r"\\texttt\{", "typst": r"`[^`]+`", "min": 2},
        ],
    },
    {
        "id": "P17",
        "name": "memo (title + 2 sections + list + link + bold)",
        "hint": ("Complete the memo with a title, two sections, a bullet list, "
                 "a hyperlink, and some bold text."),
        "full": r"""\documentclass{article}
\usepackage{hyperref}

\title{Project Status Memo}
\author{Anonymous}
\date{August 2026}

\begin{document}
\maketitle

\section{Status}

The project is on track. The key items are listed below.

\begin{itemize}
\item Core pipeline complete.
\item Benchmark running.
\item Report drafted.
\end{itemize}

\section{Next Steps}

The next milestone is the \textbf{full evaluation}. Details are available on
the project page at \url{https://example.com/memo}.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

This memo summarizes the current state of the project. The core pipeline is
complete, the benchmark is running, and a draft report is being written.

The next milestone is the full evaluation, and the relevant details are
available on the project page online.

\end{document}
""",
        "checklist": [
            {"key": "title", "label": "title", "latex": r"\\title\{|\\section\{", "typst": r"(?m)(?:^=|#set document\()"},
            {"key": "headings", "label": "2 sections", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 2},
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "link", "label": "hyperlink", "latex": r"\\href\{|\\url\{", "typst": r"#link\("},
            {"key": "bold", "label": "bold", "latex": r"\\textbf\{", "typst": r"\*[^*\s][^*]*\*"},
        ],
    },
    {
        "id": "P18",
        "name": "integration (2 sections + center + footnote + math)",
        "hint": ("Add two sections, a short centered block, a footnote, "
                 "and some inline math."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Setup}

The model uses the expression $x^2$ as a running example\footnote{The example
is chosen for simplicity.}.

\section{Layout}

The dedication below is centered:

\begin{center}
To the calibration project.
\end{center}

The remaining details are standard.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

The running example is a very simple formula whose behavior is easy to reason
about. The example accompanies the main argument throughout the report and is
referenced whenever a concrete instance is needed.

A short dedication appears partway through, and a note explains the choice of
example. Everything else follows the standard structure.

\end{document}
""",
        "checklist": [
            {"key": "headings", "label": ">=2 headings", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 2},
            {"key": "center", "label": "centered text", "latex": r"\\begin\{center\}", "typst": r"#align\(center\)"},
            {"key": "footnote", "label": "footnote", "latex": r"\\footnote\{", "typst": r"#footnote\["},
            {"key": "math", "label": "inline math", "latex": r"\$[^\$\n]+\$", "typst": r"\$[^\$\n]+\$"},
        ],
    },
    {
        "id": "P19",
        "name": "composite (heading + quote + list + code)",
        "hint": ("Add a heading, a block quotation, a bullet list, "
                 "and an inline code span."),
        "full": r"""\documentclass{article}

\begin{document}

\section{Overview}

The rule of thumb is:

\begin{quote}
Start from the simplest method and add machinery only when it pays for itself.
\end{quote}

The practical checklist is short:

\begin{itemize}
\item measure the baseline;
\item estimate the benefit;
\item decide and act.
\end{itemize}

Use the entry point \texttt{run\_experiment} to reproduce everything.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

A simple rule of thumb guides the whole project: start from the simplest
method and add machinery only when it pays for itself. The practical checklist
is short, and it is applied in the same order every time.

Everything can be reproduced with the standard entry point, and the results
are written into the usual report location.

\end{document}
""",
        "checklist": [
            {"key": "heading", "label": "heading", "latex": r"\\section\{", "typst": r"(?m)^="},
            {"key": "quote", "label": "block quote", "latex": r"\\begin\{quote\}", "typst": r"#quote[\[(]"},
            {"key": "list", "label": "bullet list", "latex": r"\\begin\{itemize\}", "typst": r"(?m)^[ \t]*- "},
            {"key": "code", "label": "inline code", "latex": r"\\texttt\{|\\verb", "typst": r"`[^`]+`"},
        ],
    },
    {
        "id": "P20",
        "name": "mini paper (title + table + figure + math + ref)",
        "hint": ("Add a title, an author, an abstract, and three sections, one "
                 "containing a table and one containing a figure, plus some "
                 "inline math and a cross-reference. Draw the figure with a "
                 "simple placeholder box (a ruled rectangle), not an external "
                 "image file, so the document compiles on its own."),
        "full": r"""\documentclass{article}

\title{A Mini Paper}
\author{Jane Doe}
\date{August 2026}

\begin{document}

\maketitle

\begin{abstract}
This mini paper ties the basic structures together.
\end{abstract}

\section{Introduction}

We study the trade-off $x^2$ as a running example.

\section{Results}

The comparison covers two methods, and the numbers are collected over an
identical workload so the ordering is meaningful.

\begin{table}[ht]
\centering
\begin{tabular}{lc}
\textbf{Method} & \textbf{Score} \\
\hline
Baseline & 0.78 \\
Calibrated & 0.91 \\
\end{tabular}
\caption{Scores of the two methods.}
\label{tab:data}
\end{table}

The results are listed in Table \ref{tab:data}.

The same comparison is drawn as a figure below.

\begin{figure}[ht]
\centering
\fbox{\rule{5cm}{2.5cm}}
\caption{The comparison in graphical form.}
\label{fig:comp}
\end{figure}

Figure \ref{fig:comp} gives the visual summary.

\section{Conclusion}

The basic structures compose cleanly.

\end{document}
""",
        "partial": r"""\documentclass{article}

\begin{document}

This mini paper ties the basic structures together. It studies a simple
trade-off and reports a small comparison in both tabular and graphical form,
with an inline formula in the text and cross-references between the pieces.

The comparison covers two methods, and the numbers are collected over an
identical workload so the ordering is meaningful.

\end{document}
""",
        "checklist": [
            {"key": "title", "label": "title+author", "latex": r"\\title\{", "typst": r"#set document\(|title:"},
            {"key": "abstract", "label": "abstract", "latex": r"(?i)abstract", "typst": r"(?i)abstract"},
            {"key": "headings", "label": ">=3 headings", "latex": r"\\section\{", "typst": r"(?m)^=", "min": 3},
            {"key": "table", "label": "table", "latex": r"\\begin\{tabular\}", "typst": r"table\("},
            {"key": "figure", "label": "figure", "latex": r"\\begin\{figure\}", "typst": r"#figure[\[(]"},
            {"key": "math", "label": "inline math", "latex": r"\$[^\$\n]+\$", "typst": r"\$[^\$\n]+\$"},
            {"key": "ref", "label": "cross-reference", "latex": r"\\ref\{", "typst": r"@[a-zA-Z0-9:_-]+"},
        ],
    },
{'id': 'P21',
  'name': 'multi-float report (2 tables + figure + 3 refs)',
  'hint': 'Complete the report so it contains TWO tables and one figure: a methods table, an '
          'ablation table, and a figure placeholder for the overview plot. Each table and the '
          'figure must have a caption and a label, the table headers must be bold, and the text '
          'must refer to all three (the two tables and the figure) by their labels.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Report}\n'
          '\n'
          'The experiments compare the proposed method against a baseline. The full\n'
          'method set is shown in Table \\ref{tab:methods}; the ablation appears in\n'
          'Table \\ref{tab:ablation}, and the overall picture is drawn in Figure\n'
          '\\ref{fig:overview}.\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lcc}\n'
          '\\textbf{Method} & \\textbf{Accuracy} & \\textbf{Loss} \\\\\n'
          'Baseline & 0.78 & 0.52 \\\\\n'
          'Calibrated & 0.91 & 0.31 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Methods and their scores.}\n'
          '\\label{tab:methods}\n'
          '\\end{table}\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Component} & \\textbf{Score} \\\\\n'
          'w/o calibration & 0.82 \\\\\n'
          'with calibration & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Ablation of the calibration component.}\n'
          '\\label{tab:ablation}\n'
          '\\end{table}\n'
          '\n'
          '\\begin{figure}[ht]\n'
          '\\centering\n'
          '\\fbox{\\rule{6cm}{3cm}}\n'
          '\\caption{Overview of the accuracy and loss trade-off.}\n'
          '\\label{fig:overview}\n'
          '\\end{figure}\n'
          '\n'
          'The calibrated method wins on both tables, and the figure confirms it.\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The experiments compare the proposed method against a baseline. The full\n'
             'method set, the ablation, and the overall picture are presented below.\n'
             '\n'
             'The calibrated method achieves the best scores throughout.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'table',
                 'label': '>=2 tables',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\(',
                 'min': 2},
                {'key': 'figure',
                 'label': 'figure placeholder',
                 'latex': '\\\\begin\\{figure\\}',
                 'typst': '#figure[\\[(]'},
                {'key': 'caption',
                 'label': '>=3 captions',
                 'latex': '\\\\caption\\{',
                 'typst': 'caption:',
                 'min': 3},
                {'key': 'header',
                 'label': 'bold table header',
                 'latex': '\\\\textbf\\{',
                 'typst': '\\*[^*]+\\*|table\\.header'},
                {'key': 'label',
                 'label': '>=3 labels',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>',
                 'min': 3}]},
 {'id': 'P22',
  'name': 'dense citation survey (cite/citep/citet + multi-key)',
  'hint': 'Complete the survey so it cites at least five references in the body, using different '
          'citation forms (plain, parenthetical, and textual) and at least one multi-author '
          'citation, and ends with a reference list for all cited keys.',
  'full': '\\documentclass{article}\n'
          '\\usepackage{natbib}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Survey}\n'
          '\n'
          'Prior work in calibration is extensive \\cite{smith2020} and has been surveyed\n'
          'by \\citet{jones2019}. The cost-aware view is developed in \\citep{lee2021}, and\n'
          'the exploration viewpoint appears in \\cite{smith2020,beta2022}. A recent\n'
          'comparison \\cite{gamma2023} reaches a similar conclusion.\n'
          '\n'
          'The reference list below collects all sources.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem[Smith (2020)]{smith2020} J. Smith. Calibration Methods. 2020.\n'
          '\n'
          '\\bibitem[Jones (2019)]{jones2019} A. Jones. Exploration Strategies. 2019.\n'
          '\n'
          '\\bibitem[Lee (2021)]{lee2021} K. Lee. Cost-Aware Design. 2021.\n'
          '\n'
          '\\bibitem[Beta (2022)]{beta2022} B. Beta. Tool Use in Agents. 2022.\n'
          '\n'
          '\\bibitem[Gamma (2023)]{gamma2023} G. Gamma. A Survey of Agent Design. 2023.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'Prior work in calibration is extensive and has been examined from several\n'
             'angles, including cost-aware design and tool use in agents.\n'
             '\n'
             'The sources are collected at the end of the survey.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'cite',
                 'label': '>=5 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 5},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P23',
  'name': 'styled table with in-cell citations',
  'hint': 'Complete the report so it contains one table whose header row is bold, with one '
          'monospace-styled cell and one italic-styled cell, and a citation appearing inside a '
          'table cell; the table must have a caption and a label and be referenced from the text; '
          'also cite a source in the body and end with a reference list.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Methods}\n'
          '\n'
          'The sources for each method are collected in Table \\ref{tab:sources}. The\n'
          'baseline is described in \\cite{jones2019}.\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lll}\n'
          '\\textbf{Method} & \\textbf{Type} & \\textbf{Source} \\\\\n'
          'A & \\textit{supervised} & \\cite{smith2020} \\\\\n'
          'B & \\texttt{rule-based} & \\cite{lee2021} \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Sources of the two methods.}\n'
          '\\label{tab:sources}\n'
          '\\end{table}\n'
          '\n'
          'The reference list follows.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Rule-Based Systems. 2020.\n'
          '\n'
          '\\bibitem{jones2019} A. Jones. Baseline Models. 2019.\n'
          '\n'
          '\\bibitem{lee2021} K. Lee. Learning Systems. 2021.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The sources for each method are collected below. The baseline follows a\n'
             'standard recipe, and the other method uses a different design.\n'
             '\n'
             'The details are discussed in the following section.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'table',
                 'label': 'table',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\('},
                {'key': 'header',
                 'label': 'bold header row',
                 'latex': '\\\\textbf\\{',
                 'typst': '\\*[^*]+\\*|table\\.header'},
                {'key': 'styled',
                 'label': 'mono + italic cells',
                 'latex': '\\\\texttt\\{|\\\\textit\\{',
                 'typst': '`[^`]+`|_[^_]+_',
                 'min': 2},
                {'key': 'caption',
                 'label': 'caption',
                 'latex': '\\\\caption\\{',
                 'typst': 'caption:'},
                {'key': 'label',
                 'label': 'table label',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>'},
                {'key': 'cite',
                 'label': '>=3 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 3},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P24',
  'name': 'footnote-dense memo (3 footnotes, one cites)',
  'hint': 'Complete the memo so it contains at least three footnotes, one of which contains a '
          'citation; also cite one source in the body and end with a reference list.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Notes}\n'
          '\n'
          'The calibrated approach was introduced in an earlier study\\footnote{The\n'
          'original proposal appears in \\cite{smith2020}.} and later refined in\n'
          'follow-up work\\footnote{The refinement is described in the journal\n'
          'version.} A third line of work takes a different route\\footnote{See the\n'
          'discussion in \\cite{jones2019} for an overview.}. The idea is standard in\n'
          'the field \\cite{lee2021}.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Calibration Methods. 2020.\n'
          '\n'
          '\\bibitem{jones2019} A. Jones. Exploration Strategies. 2019.\n'
          '\n'
          '\\bibitem{lee2021} K. Lee. Cost-Aware Design. 2021.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The calibrated approach was introduced in an earlier study and later refined\n'
             'in follow-up work. A third line of work takes a different route. The idea is\n'
             'standard in the field.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'footnote',
                 'label': '>=3 footnotes',
                 'latex': '\\\\footnote\\{',
                 'typst': '#footnote\\[',
                 'min': 3},
                {'key': 'cite',
                 'label': '>=3 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 3},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P25',
  'name': 'technical note (quote + citation + code)',
  'hint': 'Complete the note so it contains a block quotation that itself cites a source, at least '
          'two inline code fragments, and one citation in the body, ending with a reference list.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Note}\n'
          '\n'
          'A guiding principle is often quoted:\n'
          '\\begin{quote}\n'
          'Spend tokens on information only when it is worth more than it costs '
          '\\cite{smith2020}.\n'
          '\\end{quote}\n'
          'The entry point is invoked with \\texttt{uv run experiment}, and results are\n'
          'written by the \\verb|collect_scores| helper. The claim is examined in '
          '\\cite{jones2019}.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Cost Principles. 2020.\n'
          '\n'
          '\\bibitem{jones2019} A. Jones. A Study of Agents. 2019.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'A guiding principle is often quoted, and the claim is examined in the body of\n'
             'the note. The relevant entry points and helpers are described below.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'quote',
                 'label': 'block quote',
                 'latex': '\\\\begin\\{quote\\}',
                 'typst': '#quote[\\[(]'},
                {'key': 'code',
                 'label': '>=2 code spans',
                 'latex': '\\\\texttt\\{|\\\\verb',
                 'typst': '`[^`]+`',
                 'min': 2},
                {'key': 'cite',
                 'label': '>=2 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 2},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P26',
  'name': 'short structured paper (abstract + table + figure + cite)',
  'hint': 'Complete the paper so it has a title, an abstract, two sections, a table with a caption '
          'and label, a figure placeholder with a caption and label, one citation, and one '
          'footnote; reference the table and figure from the text and end with a reference list.',
  'full': '\\documentclass{article}\n'
          '\\title{A Short Study}\n'
          '\\author{Jane Doe}\n'
          '\\date{August 2026}\n'
          '\\begin{document}\n'
          '\\maketitle\n'
          '\n'
          '\\begin{abstract}\n'
          'This study combines a table, a figure, a citation, and a footnote.\n'
          '\\end{abstract}\n'
          '\n'
          '\\section{Setup}\n'
          '\n'
          'The trade-off is introduced in \\cite{smith2020}\\footnote{See the appendix\n'
          'of that paper for the derivation.}. We report a small comparison.\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Method} & \\textbf{Score} \\\\\n'
          'Baseline & 0.78 \\\\\n'
          'Calibrated & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Scores of the two methods.}\n'
          '\\label{tab:data}\n'
          '\\end{table}\n'
          '\n'
          'The results are listed in Table \\ref{tab:data}.\n'
          '\n'
          '\\begin{figure}[ht]\n'
          '\\centering\n'
          '\\fbox{\\rule{5cm}{2.5cm}}\n'
          '\\caption{The comparison in graphical form.}\n'
          '\\label{fig:comp}\n'
          '\\end{figure}\n'
          '\n'
          'Figure \\ref{fig:comp} shows the same numbers as a plot.\n'
          '\n'
          '\\section{Discussion}\n'
          '\n'
          'The numbers confirm the expected ordering.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Cost-Aware Design. 2020.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The study combines a table, a figure, a citation, and a footnote into one\n'
             'short paper. The setup and the comparison are described below, and the\n'
             'numbers confirm the expected ordering.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'title',
                 'label': 'title',
                 'latex': '\\\\title\\{',
                 'typst': '#set document\\(|title:'},
                {'key': 'abstract',
                 'label': 'abstract',
                 'latex': '(?i)abstract',
                 'typst': '(?i)abstract'},
                {'key': 'headings',
                 'label': '>=2 headings',
                 'latex': '\\\\section\\{',
                 'typst': '(?m)^=',
                 'min': 2},
                {'key': 'table',
                 'label': 'table',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\('},
                {'key': 'figure',
                 'label': 'figure placeholder',
                 'latex': '\\\\begin\\{figure\\}',
                 'typst': '#figure[\\[(]'},
                {'key': 'caption',
                 'label': '>=2 captions',
                 'latex': '\\\\caption\\{',
                 'typst': 'caption:',
                 'min': 2},
                {'key': 'label',
                 'label': '>=2 labels',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>',
                 'min': 2},
                {'key': 'cite',
                 'label': 'citation',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+'},
                {'key': 'footnote',
                 'label': 'footnote',
                 'latex': '\\\\footnote\\{',
                 'typst': '#footnote\\['},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P27',
  'name': 'technical note (3 sections + styled table + equation)',
  'hint': 'Complete the note so it has three sections, a table with a bold header and one '
          'italic-styled cell, a numbered equation with a label, one footnote, and two inline code '
          'fragments; give the table a caption and a label, and reference the table and the '
          'equation from the text.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Introduction}\n'
          '\n'
          'The loss is computed as follows:\n'
          '\\begin{equation}\n'
          'L = x^2 + \\alpha\n'
          '\\label{eq:loss}\n'
          '\\end{equation}\n'
          '\n'
          '\\section{Method}\n'
          '\n'
          'The training uses \\texttt{adam} and \\texttt{cross-entropy}\\footnote{Both\n'
          'defaults follow the reference implementation.}. The scores are in Table\n'
          '\\ref{tab:scores}.\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Model} & \\textbf{Score} \\\\\n'
          'Baseline & 0.78 \\\\\n'
          '\\emph{Proposed} & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Model scores.}\n'
          '\\label{tab:scores}\n'
          '\\end{table}\n'
          '\n'
          '\\section{Discussion}\n'
          '\n'
          'Equation \\ref{eq:loss} drives the objective.\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The loss is computed during training and drives the objective of the model.\n'
             'The training follows the reference implementation, and the scores are\n'
             'reported below.\n'
             '\n'
             'The results are summarized in the final section.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'headings',
                 'label': '>=3 headings',
                 'latex': '\\\\section\\{',
                 'typst': '(?m)^=',
                 'min': 3},
                {'key': 'equation',
                 'label': 'numbered equation',
                 'latex': '\\\\begin\\{equation\\}',
                 'typst': '\\$[^\\n$]+\\$'},
                {'key': 'label',
                 'label': '>=2 labels',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>',
                 'min': 2},
                {'key': 'table',
                 'label': 'table',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\('},
                {'key': 'header',
                 'label': 'bold header row',
                 'latex': '\\\\textbf\\{',
                 'typst': '\\*[^*]+\\*|table\\.header'},
                {'key': 'footnote',
                 'label': 'footnote',
                 'latex': '\\\\footnote\\{',
                 'typst': '#footnote\\['},
                {'key': 'code',
                 'label': '>=2 code spans',
                 'latex': '\\\\texttt\\{|\\\\verb',
                 'typst': '`[^`]+`',
                 'min': 2}]},
 {'id': 'P28',
  'name': 'citations everywhere (quote + footnote + table cell)',
  'hint': 'Complete the document so a citation appears inside a block quotation, inside a '
          'footnote, and inside a table cell, plus two citations in the body text; end with a '
          'reference list for all cited keys.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Sources}\n'
          '\n'
          'A principle is quoted:\n'
          '\\begin{quote}\n'
          'The model should only spend tokens when information pays for itself \\cite{smith2020}.\n'
          '\\end{quote}\n'
          '\n'
          'The claim is standard \\cite{jones2019}\\footnote{See also \\cite{lee2021} for\n'
          'a longer treatment.}. The sources per method are:\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{ll}\n'
          '\\textbf{Method} & \\textbf{Source} \\\\\n'
          'A & \\cite{beta2022} \\\\\n'
          'B & \\cite{gamma2023} \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Method sources.}\n'
          '\\label{tab:src}\n'
          '\\end{table}\n'
          '\n'
          'The reference list follows.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Cost Principles. 2020.\n'
          '\n'
          '\\bibitem{jones2019} A. Jones. Baseline Models. 2019.\n'
          '\n'
          '\\bibitem{lee2021} K. Lee. Learning Systems. 2021.\n'
          '\n'
          '\\bibitem{beta2022} B. Beta. Tool Use. 2022.\n'
          '\n'
          '\\bibitem{gamma2023} G. Gamma. A Survey. 2023.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'A principle is quoted below, and the claim is standard in the literature. The\n'
             'sources per method are listed in a table in the full document.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'cite',
                 'label': '>=5 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 5},
                {'key': 'quote',
                 'label': 'block quote',
                 'latex': '\\\\begin\\{quote\\}',
                 'typst': '#quote[\\[(]'},
                {'key': 'footnote',
                 'label': 'footnote',
                 'latex': '\\\\footnote\\{',
                 'typst': '#footnote\\['},
                {'key': 'table',
                 'label': 'table',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\('},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P29',
  'name': 'two tables + numbered equation + cross-refs',
  'hint': 'Complete the report so it contains two tables and one numbered equation, each with a '
          'label; reference the two tables and the equation from the text; add one citation and '
          'end with a reference list.',
  'full': '\\documentclass{article}\n'
          '\\begin{document}\n'
          '\n'
          '\\section{Results}\n'
          '\n'
          'The scores are in Table \\ref{tab:main} and the ablation in Table\n'
          '\\ref{tab:abl}. The combined objective is defined in Equation \\ref{eq:comb}.\n'
          '\n'
          '\\begin{equation}\n'
          's = x^2 + \\alpha\n'
          '\\label{eq:comb}\n'
          '\\end{equation}\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Model} & \\textbf{Score} \\\\\n'
          'Baseline & 0.78 \\\\\n'
          'Calibrated & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Main scores.}\n'
          '\\label{tab:main}\n'
          '\\end{table}\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Config} & \\textbf{Score} \\\\\n'
          'base & 0.80 \\\\\n'
          'full & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Ablation scores.}\n'
          '\\label{tab:abl}\n'
          '\\end{table}\n'
          '\n'
          'The ordering is consistent with \\cite{smith2020}.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Calibration Methods. 2020.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The scores, the ablation, and the combined objective are presented below.\n'
             'The ordering is consistent with prior results.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'equation',
                 'label': 'numbered equation',
                 'latex': '\\\\begin\\{equation\\}',
                 'typst': '\\$[^\\n$]+\\$'},
                {'key': 'label',
                 'label': '>=3 labels',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>',
                 'min': 3},
                {'key': 'table',
                 'label': '>=2 tables',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\(',
                 'min': 2},
                {'key': 'caption',
                 'label': '>=2 captions',
                 'latex': '\\\\caption\\{',
                 'typst': 'caption:',
                 'min': 2},
                {'key': 'cite',
                 'label': 'citation',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+'},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
 {'id': 'P30',
  'name': 'full paper (all structures)',
  'hint': 'Complete the full paper: a title and abstract, three sections, two tables and one '
          'figure placeholder (each with caption and label), a numbered equation with a label, '
          'three footnotes, three citations, one inline code fragment, and a block quotation; '
          'cross-reference the tables, figure, and equation from the text and end with a reference '
          'list.',
  'full': '\\documentclass{article}\n'
          '\\title{The Complete Study}\n'
          '\\author{Jane Doe}\n'
          '\\date{August 2026}\n'
          '\\begin{document}\n'
          '\\maketitle\n'
          '\n'
          '\\begin{abstract}\n'
          'This paper combines every structure: tables, a figure, an equation,\n'
          'footnotes, citations, code, and a quotation.\n'
          '\\end{abstract}\n'
          '\n'
          '\\section{Introduction}\n'
          '\n'
          'A principle is often quoted:\n'
          '\\begin{quote}\n'
          'Measure the tool before you trust the agent with it \\cite{smith2020}.\n'
          '\\end{quote}\n'
          'The setup runs with \\texttt{uv run experiment}\\footnote{See the project\n'
          'README\\cite{jones2019}.}.\n'
          '\n'
          '\\section{Results}\n'
          '\n'
          'The main scores are in Table \\ref{tab:main}, the ablation in Table\n'
          '\\ref{tab:abl}, and the overview in Figure \\ref{fig:overview}. The objective\n'
          'is defined in Equation \\ref{eq:obj}\\footnote{The derivation appears in the\n'
          'appendix.}.\n'
          '\n'
          '\\begin{equation}\n'
          's = x^2 + \\alpha\n'
          '\\label{eq:obj}\n'
          '\\end{equation}\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Model} & \\textbf{Score} \\\\\n'
          'Baseline & 0.78 \\\\\n'
          'Calibrated & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Main scores.}\n'
          '\\label{tab:main}\n'
          '\\end{table}\n'
          '\n'
          '\\begin{table}[ht]\n'
          '\\centering\n'
          '\\begin{tabular}{lc}\n'
          '\\textbf{Config} & \\textbf{Score} \\\\\n'
          'base & 0.80 \\\\\n'
          'full & 0.91 \\\\\n'
          '\\end{tabular}\n'
          '\\caption{Ablation scores.}\n'
          '\\label{tab:abl}\n'
          '\\end{table}\n'
          '\n'
          '\\begin{figure}[ht]\n'
          '\\centering\n'
          '\\fbox{\\rule{5cm}{2.5cm}}\n'
          '\\caption{Overview plot.}\n'
          '\\label{fig:overview}\n'
          '\\end{figure}\n'
          '\n'
          '\\section{Discussion}\n'
          '\n'
          'The ordering matches earlier work \\cite{lee2021}\\footnote{See also the\n'
          'survey \\cite{gamma2023}.}. The complete picture supports the claim.\n'
          '\n'
          '\\begin{thebibliography}{9}\n'
          '\n'
          '\\bibitem{smith2020} J. Smith. Cost Principles. 2020.\n'
          '\n'
          '\\bibitem{jones2019} A. Jones. Project Notes. 2019.\n'
          '\n'
          '\\bibitem{lee2021} K. Lee. Learning Systems. 2021.\n'
          '\n'
          '\\bibitem{gamma2023} G. Gamma. A Survey. 2023.\n'
          '\n'
          '\\end{thebibliography}\n'
          '\n'
          '\\end{document}\n',
  'partial': '\\documentclass{article}\n'
             '\\begin{document}\n'
             '\n'
             'The study combines several structures into a single document. The setup is\n'
             'described below, and the complete comparison is presented at the end.\n'
             '\n'
             'The measurements cover two configurations, and the full comparison supports\n'
             'the main claim of the study.\n'
             '\n'
             '\\end{document}\n',
  'checklist': [{'key': 'title',
                 'label': 'title',
                 'latex': '\\\\title\\{',
                 'typst': '#set document\\(|title:'},
                {'key': 'abstract',
                 'label': 'abstract',
                 'latex': '(?i)abstract',
                 'typst': '(?i)abstract'},
                {'key': 'headings',
                 'label': '>=3 headings',
                 'latex': '\\\\section\\{',
                 'typst': '(?m)^=',
                 'min': 3},
                {'key': 'table',
                 'label': '>=2 tables',
                 'latex': '\\\\begin\\{tabular\\}',
                 'typst': 'table\\(',
                 'min': 2},
                {'key': 'figure',
                 'label': 'figure placeholder',
                 'latex': '\\\\begin\\{figure\\}',
                 'typst': '#figure[\\[(]'},
                {'key': 'equation',
                 'label': 'numbered equation',
                 'latex': '\\\\begin\\{equation\\}',
                 'typst': '\\$[^\\n$]+\\$'},
                {'key': 'label',
                 'label': '>=3 labels',
                 'latex': '\\\\label\\{',
                 'typst': '<[a-zA-Z0-9:_-]+>',
                 'min': 3},
                {'key': 'cite',
                 'label': '>=3 citations',
                 'latex': '\\\\cite',
                 'typst': '@[a-zA-Z0-9:_-]+',
                 'min': 3},
                {'key': 'footnote',
                 'label': '>=3 footnotes',
                 'latex': '\\\\footnote\\{',
                 'typst': '#footnote\\[',
                 'min': 3},
                {'key': 'code',
                 'label': 'code span',
                 'latex': '\\\\texttt\\{|\\\\verb',
                 'typst': '`[^`]+`'},
                {'key': 'quote',
                 'label': 'block quote',
                 'latex': '\\\\begin\\{quote\\}',
                 'typst': '#quote[\\[(]'},
                {'key': 'bib',
                 'label': 'reference list',
                 'latex': '\\\\bibitem|thebibliography',
                 'typst': '(?im)^=+\\s*references\\b|#bibliography\\s*\\('}]},
]

# Locked 20-task paradigm (paper main table + all cross-model runs on qwen/glm/kimi).
# All 30 tasks stay in TASKS for reproducibility. The 10 excluded simple tasks
# (P3,P5,P7,P8,P10,P11,P12,P14,P18,P19) are pure-ceiling across all 6 conditions
# and their construct is already stressed harder by a P21-P30 hard task, so they
# carry no discrimination; keeping them only diluted the descriptive gap.
PARADIGM_TASKS_20 = ([
    "P1", "P2", "P4", "P6", "P9", "P13", "P15", "P16", "P17", "P20",
] + ["P%02d" % i for i in range(21, 31)])


def checklist_for(task: dict, fmt: str) -> list:
    key = "typst" if fmt == "typst" else "latex"
    items = []
    for c in task["checklist"]:
        rx = c.get(key)
        if not rx:
            continue
        items.append({"key": c["key"], "label": c["label"],
                      "regex": rx, "min": c.get("min", 1)})
    return items


if __name__ == "__main__":
    for t in TASKS:
        print(f"{t['id']}  {t['name']}: {len(t['checklist'])} checklist items")