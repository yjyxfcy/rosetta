"""Representative everyday LaTeX documents for the LaTeX -> Typst adapter.

The corpus is intentionally made of small, self-contained documents.  Each
case isolates a document feature so a failure can be attributed to a syntax
family instead of a large mixed example.  This is a practical regression
corpus, not a claim to support all of LaTeX.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    source: str
    # Human-readable signals to inspect in the translated source/render.
    signals: tuple[str, ...] = ()
    expected: str = "translate"  # translate, or visibly refuse an unsupported feature
    structures: tuple[str, ...] = ()  # regexes for required Typst structure


def doc(body: str, preamble: str = "") -> str:
    return ("\\documentclass{article}\n" + preamble
            + "\\begin{document}\n" + body + "\n\\end{document}\n")


CASES = [
    Case("prose_emphasis", "prose and typography", doc(
        r"A \textbf{bold} word, \emph{emphasis}, \texttt{code}, and ``quoted text''."),
         ("bold", "emphasis", "code")),
    Case("sections_starred", "sectioning", doc(
        r"\section{Overview}First paragraph.\subsection*{Unnumbered note}Second paragraph."),
         ("Overview", "Unnumbered note")),
    Case("paragraphs_spacing", "paragraphs and spacing", doc(
        "First paragraph.\\par\\smallskip Second paragraph with\\\\a forced line break."),
         ("First paragraph", "Second paragraph")),
    Case("inline_math", "inline mathematics", doc(
        r"The estimate is $\hat{\theta}_{n+1}=\frac{1}{n}\sum_{i=1}^{n}X_i$."),
         ("The estimate is",)),
    Case("display_math", "display equations", doc(
        r"The identity is \[ E = mc^2, \qquad \int_0^1 x^2\,dx = \frac{1}{3}. \]."),
         ("The identity is",)),
    Case("aligned_equations", "aligned equations", doc(
        r"The expansion is \begin{align} f(x) &= (x+1)^2 \\ &= x^2+2x+1. \end{align}"),
         ("The expansion is",), structures=(r"#math\.equation", r"&",)),
    Case("fractions_roots", "fractions and radicals", doc(
        r"The roots are \[x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}.\]"),
         ("The roots are",)),
    Case("operators_limits", "operators and limits", doc(
        r"The series converges to \[\lim_{n\to\infty}\sum_{k=1}^{n}\frac{1}{k^2}=\frac{\pi^2}{6}.\]"),
         ("The series converges to",)),
    Case("text_in_math", "text and operators in mathematics", doc(
        r"The definition is \[\mathrm{Var}(X)=\mathbb{E}[(X-\mathbb{E}[X])^2],\quad \text{where }X\sim P.\]"),
         ("The definition is",)),
    Case("accents_vectors", "accents and vectors", doc(
        r"For $\mathbf{v}=\overrightarrow{AB}$, let $\tilde{x}$ and $\bar{x}$ denote estimates."),
         ("For", "denote estimates")),
    Case("matrix_determinant", "matrices", doc(
        r"The determinant is \[A=\begin{pmatrix}a&b\\c&d\end{pmatrix},\quad \det(A)=ad-bc.\]"),
         ("The determinant is",), structures=(r"mat\(",)),
    Case("piecewise", "piecewise functions", doc(
        r"Define the function by \[f(x)=\begin{cases}x^2,&x\ge0,\\-x,&x<0.\end{cases}\]"),
         ("Define the function by",), structures=(r"cases\(",)),
    Case("lists_nested", "nested lists", doc(
        r"\begin{enumerate}\item First\begin{itemize}\item Nested detail\end{itemize}\item Second\end{enumerate}"),
         ("First", "Nested detail", "Second")),
    Case("table_basic", "tables", doc(
        r"\begin{tabular}{lrr}\hline Item & Count & Mean \\\hline A & 3 & 1.5 \\ B & 4 & 2.0 \\\hline\end{tabular}"),
         ("Item", "Count", "Mean"), structures=(r"#table\(",)),
    Case("tabularx_flexible_columns", "tables", doc(
        r"\begin{tabularx}{\textwidth}{lX}Name & Description \\ A & A long description.\end{tabularx}"),
         ("Name", "Description", "A long description."),
         structures=(r"#block\(width: 100%\)", r"columns: \(auto, 1fr\)",
                     r"table\.cell\.where\(x: 1\)", r"par\(justify: true\)")),
    Case("table_vertical_rules", "tables and borders", doc(
        r"\begin{tabularx}{\textwidth}{|l|X|}\hline Item & Description \\\hline A & A long description. \\\hline\end{tabularx}"),
         ("Item", "Description", "A long description."),
         structures=(r"table\.vline\(x: 0", r"table\.vline\(x: 1",
                     r"position: end")),
    Case("table_fixed_paragraph_column", "tables and wrapping", doc(
        r"\begin{tabular}{lp{2cm}}Item & A description that wraps at a fixed width. \\ A & Another description.\end{tabular}"),
         ("Item", "A description that wraps", "Another description."),
         structures=(r"columns: \(auto, 2cm\)", r"par\(justify: true\)")),
    Case("table_explicit_linebreak", "tables and wrapping", doc(
        r"\begin{tabular}{lp{3cm}}Item & first line\newline second line \\ A & Another description.\end{tabular}"),
         ("Item", "first line", "second line", "Another description."),
         structures=(r"first line#linebreak\(\) second line",)),
    Case("table_optional_row_spacing", "tables and unsupported spacing", doc(
        r"\begin{tabular}{ll}Item & Value \\[1em] A & 1\end{tabular}"),
         expected="visible_refusal_or_passthrough"),
    Case("table_float_caption_reference", "tables and references", doc(
        r"See Table~\ref{tab:summary}.\begin{table}[ht]\centering\caption{A summary table}\label{tab:summary}\begin{tabular}{lc}\hline Item & Count \\\hline A & 3 \\\hline\end{tabular}\end{table}"),
         ("See", "A summary table", "Item", "Count"),
         structures=(r"#figure\(", r"caption: \[A summary table\]",
                     r"<tab-summary>", r"@tab-summary")),
    Case("longtable_plain_rows", "tables and pagination", doc(
        r"\begin{longtable}{lp{4cm}}Name & Notes \\ Alpha & A longer note that wraps in the fixed-width column. \\ Beta & Another note.\end{longtable}"),
         ("Name", "Alpha", "wraps in the fixed-width column", "Beta"),
         structures=(r"columns: \(auto, 4cm\)",)),
    Case("longtable_repeated_header", "tables and pagination", doc(
        r"\begin{longtable}{ll}\hline Name & Value \\ \endfirsthead \hline Name & Value \\ \endhead \hline Alpha & 1 \\ Beta & 2\end{longtable}"),
         ("Name", "Value", "Alpha", "Beta"),
         structures=(r"table\.header\(", r"table\.hline\(\)")),
    Case("longtable_repeated_multicolumn_header", "tables and pagination", doc(
        r"\begin{longtable}{lcc}\hline\multicolumn{3}{c}{Group summary} \\ \endfirsthead \hline\multicolumn{3}{c}{Group summary} \\ \endhead \hline Item & A & B \\ Alpha & 1 & 2\end{longtable}"),
         ("Group summary", "Item", "Alpha"),
         structures=(r"table\.header\(", r"table\.cell\(colspan: 3\)")),
    Case("longtable_captioned_and_referenceable", "tables and pagination", doc(
        r"See Table~\ref{tab:results}. \begin{longtable}{ll}\caption{Task results}\label{tab:results}\\ \hline Column & Value \\ \endfirsthead \hline Column & Value \\ \endhead \hline Alpha & 1 \\ Beta & 2\end{longtable}"),
         ("See", "Task results", "Alpha"),
         structures=(r"caption: \[Task results\]", r"<tab-results>",
                     r"@tab-results", r"table\.header\(")),
    Case("longtable_mismatched_header_boundary", "tables and unsupported pagination", doc(
        r"\begin{longtable}{ll}Name & Value \\ \endfirsthead Other & Value \\ \endhead Alpha & 1\end{longtable}"),
         expected="visible_refusal_or_passthrough"),
    Case("longtable_literal_header_difference_boundary", "tables and unsupported pagination", doc(
        r"\begin{longtable}{ll}\verb|alpha  beta| & Value \\ \endfirsthead \verb|alpha beta| & Value \\ \endhead Alpha & 1\end{longtable}"),
         expected="visible_refusal_or_passthrough"),
    Case("partial_rule_boundary", "tables and unsupported formatting", doc(
        r"\begin{tabular}{ll}Group & Value \\\cline{1-1}A & 1\end{tabular}"),
         expected="visible_refusal_or_passthrough"),
    Case("cell_color_boundary", "tables and unsupported formatting", doc(
        r"\begin{tabular}{ll}\rowcolor[HTML]{FFFF00}A & 1\end{tabular}"),
         expected="visible_refusal_or_passthrough"),
    Case("theorem_proof", "theorem and proof", doc(
        r"\newtheorem{theorem}{Theorem}\begin{theorem}If $n$ is even, then $n^2$ is even.\end{theorem}\begin{proof}Write $n=2k$. Then $n^2=4k^2$.\end{proof}"),
         ("even", "Write")),
    Case("labels_refs", "labels and references", doc(
        r"\section{Method}\label{sec:method}See Section~\ref{sec:method} for details."),
         ("Method", "See Section", "for details")),
    Case("citation_bibitem", "citations", doc(
        r"Prior work supports this result \cite{sample}.\begin{thebibliography}{9}\bibitem{sample}A. Author. A useful paper. 2024.\end{thebibliography}"),
         ("Prior work", "A useful paper"), structures=(r"\[1\]", r"1\. A\. Author")),
    Case("verbatim_code", "code and verbatim", doc(
        "\\begin{verbatim}\nfor i in range(3):\n    print(i)\n\\end{verbatim}"),
         ("print", "range")),
    Case("quote_block", "quotation", doc(
        r"\begin{quote}A short quotation with \emph{emphasis}.\end{quote}"),
         ("quotation", "emphasis")),
    Case("custom_command", "user-defined commands", doc(
        r"\newcommand{\R}{\mathbb{R}}For $x\in\R$, define $f(x)=x^2$."),
         ("For", "define"), structures=(r'bb\("R"\)',)),
    Case("page_setup", "page setup", doc(
        r"\section{Notes}A short page-layout example.",
        r"\usepackage[margin=1in]{geometry}"),
         ("Notes", "page")),
    Case("chinese_mixed", "Unicode and CJK text", doc(
        "\\section{线性代数作业}\n姓名：张三\n\n已知 $A=\\begin{pmatrix}1&2\\\\3&4\\end{pmatrix}$，求 $\\det(A)$。"),
         ("线性代数", "张三", "det")),
    Case("graphics_placeholder", "figures and captions", doc(
        r"\begin{figure}\centering\rule{2cm}{1cm}\caption{A placeholder diagram}\label{fig:demo}\end{figure}"),
         ("A placeholder diagram",), expected="visible_refusal_or_passthrough",
         structures=(r"(?:#line|#rect|#image)",)),
    Case("single_file_local_graphic", "figures and images", doc(
        r"Figure: \includegraphics[width=1cm]{figures/plot.png}."),
         expected="visible_refusal_or_passthrough"),
    Case("multi_feature_note", "mixed short report", doc(
        r"\section{Results}We observe $\bar{x}=2.5$ (Table~\ref{tab:data}).\begin{tabular}{lc}\hline Group&Mean\\\hline A&2.5\\\hline\end{tabular}\label{tab:data}\begin{itemize}\item Stable across samples.\end{itemize}"),
         ("Results", "We observe", "Stable across samples")),
    Case("math_delimiters", "math delimiters", doc(
        r"Inline \(a^2+b^2=c^2\), display $$a^2+b^2=c^2$$, and \(\alpha\)."),
         ("a", "alpha")),
    Case("equation_numbering", "numbered equations", doc(
        r"\begin{equation}\label{eq:energy}E=mc^2\end{equation}Equation~\ref{eq:energy} is widely known."),
         ("Equation", "is widely known"), structures=(r"#set math\.equation", r"<eq-energy>", r"@eq-energy")),
    Case("gathered_split", "equation grouping", doc(
        r"\begin{equation*}\begin{split}a+b &= c \\ d+e &= f\end{split}\end{equation*}"),
         ("a", "d")),
    Case("array_math", "math arrays", doc(
        r"The identity matrix is \[\left(\begin{array}{cc}1&0\\0&1\end{array}\right)=I.\]"),
         ("The identity matrix is",)),
    Case("macro_argument", "parameterized user macros", doc(
        r"\newcommand{\sq}[1]{#1^2}For $x\in\mathbb{R}$, $\sq{x}=x^2$."),
         ("For",)),
    Case("booktabs_table", "publication tables", doc(
        r"\begin{tabular}{lrr}\toprule Method & Pass & Cost \\\midrule Bare & 8 & 120 \\ Rosetta & 10 & 90 \\\bottomrule\end{tabular}"),
         ("Method", "Rosetta", "Cost")),
    Case("multicolumn_table", "spanning table cells", doc(
        r"\begin{tabular}{ll}\hline\multicolumn{2}{c}{Summary}\\\hline A&B\\\hline\end{tabular}"),
         ("Summary", "A", "B"), structures=(r"colspan:\s*2",)),
    Case("list_custom_labels", "custom list labels", doc(
        r"\begin{enumerate}\item[(a)] First condition\item[(b)] Second condition\end{enumerate}"),
         ("First condition", "Second condition"), structures=(r"(?s)\(a\).*?\(b\)",)),
    Case("footnote_url", "footnotes and links", doc(
        r"See the project page\footnote{A note with useful context} at \url{https://example.org/tool}."),
         ("project page", "example.org")),
    Case("color_text", "colored text", doc(
        r"\textcolor{blue}{Important result}: $x>0$.", r"\usepackage{xcolor}"),
         ("Important result", "x")),
    Case("title_abstract", "document title and abstract", doc(
        r"\title{A Short Report}\author{Ada Example}\date{2026}\maketitle\begin{abstract}A concise summary.\end{abstract}\section{Body}Text.",
        r"\usepackage{abstract}"),
         ("A Short Report", "A concise summary", "Body")),
    Case("center_minipage", "alignment and grouped layout", doc(
        r"\begin{center}\begin{minipage}{0.7\textwidth}A centered note.\end{minipage}\end{center}"),
         ("A centered note",)),
    Case("page_break", "page control", doc(
        r"First page.\newpage Second page.\clearpage Third page."),
         ("First page", "Second page", "Third page")),
    Case("line_spacing", "line spacing", doc(
        r"\begin{spacing}{1.5}A paragraph with increased line spacing.\end{spacing}",
        r"\usepackage{setspace}"),
         ("increased line spacing",)),
    Case("integrated_homework", "integrated homework document", doc(
        r"""\section{Problem 1: Linear Algebra}
Let $A=\begin{pmatrix}2&1\\1&2\end{pmatrix}$. Its characteristic polynomial is
\begin{align*}
\det(A-\lambda I)&=(2-\lambda)^2-1\\
&=(\lambda-1)(\lambda-3).
\end{align*}
Therefore the eigenvalues are $1$ and $3$.
\subsection{Proof}
\begin{proof}The determinant vanishes exactly at the two roots above.\end{proof}
\section{Summary}
\begin{itemize}\item The matrix is symmetric.\item Both eigenvalues are real.\end{itemize}
\begin{tabular}{lc}\hline Quantity&Value\\\hline Trace&4\\Determinant&3\\\hline\end{tabular}"""),
         ("Linear Algebra", "eigenvalues", "symmetric", "Trace", "Determinant"),
         structures=(r"mat\(", r"#table\(", r"#math\.equation")),
    Case("tikz_graphic", "diagram package boundary", doc(
        r"\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}"),
         ("draw",), expected="visible_refusal_or_passthrough"),
]
