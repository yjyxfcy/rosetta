# -*- coding: utf-8 -*-
"""Hand-written NATIVE Typst world documents for the 20-task paradigm.

Each entry is the native-Typst *partial* that the four Typst conditions
(bare_typst / typst_guide / typst_retry / typst_skill) read, and the source the
compat layer's new->old translation turns into the LaTeX view that bare_latex
and compat_typst read (byte-identical inputs, controlling the earlier confound).

Faithful to the LaTeX partial in ``tasks.py``: identical body prose, and the
same completion gap (every checklist-targeted structure is absent), but
authored directly in Typst -- no preamble, ``= Heading`` for retained sections.

Authoring constraints (enforced by setup.py's isolation gate):
  1. ``compile_typst(hand)``                 == True   (bare_typst reads it)
  2. ``checklist_score(hand, "typst")``      == 0.0    (gap preserved)
  3. ``compile_latex(new_to_old(hand))``     == True   (view usable)
  4. ``checklist_score(view, "latex")``      == 0.0    (no leaked structure)
"""
from __future__ import annotations

PAGE_SET = "#set page(paper: \"a4\", margin: 1in)"

NATIVE_TYPS: dict[str, str] = {
    "P1": """#set page(paper: "a4", margin: 1in)

This short note develops a self-contained analysis of cost-aware exploration:
an agent with a limited budget must decide how often to gather new information
rather than act on what it already knows. We study how much exploration is
worthwhile when every additional piece of information has a cost.

The core argument is that a small, well-calibrated amount of exploration is
almost always worth its cost, while open-ended exploration quickly consumes
the budget and leaves too little for acting. A simple rule of thumb follows
from this trade-off and is illustrated on a small example.

The note closes with a short discussion of limitations and possible extensions.
""",

    "P2": """#set page(paper: "a4", margin: 1in)

= Resources

Useful links for this project are listed below.
""",

    "P4": """#set page(paper: "a4", margin: 1in)

= Related Work

Prior work in this area is extensive: there are well-studied threads on
calibration of model predictions, on the design of exploration strategies, and
on the role of tool use in autonomous agents.

Each of these strands informs the present approach, and we point the reader to
the most relevant references below.
""",

    "P6": """#set page(paper: "a4", margin: 1in)

Let us describe the method and its setup here. The method proceeds in three
stages: a preprocessing step, a learning step, and a decoding step. Each stage
is explained below.

The preprocessing step normalizes the raw input into a common representation so
that later stages can share one format. The learning step then fits a compact
model on the prepared data. Finally, the decoding step turns the model output
into the final answer.

The experiments confirm that every stage contributes to accuracy and that the
pipeline behaves consistently across different input lengths.
""",

    "P9": """#set page(paper: "a4", margin: 1in)

The study is organized as a sequence of preparation and evaluation steps. The
preparation involves normalizing the raw records and splitting them into
training and test sets. The evaluation then runs the calibrated pipeline and
compares it against the baseline, collecting a numeric score for each method.

All steps are run in the same fixed order for every repetition, and the scores
are averaged across the repetitions before reporting.
""",

    "P13": """#set page(paper: "a4", margin: 1in)

The report opens with a short dedication before turning to the technical
content. The dedication thanks the readers and sets the tone for the rest of
the document.

After the preliminary remarks, the main sections describe the method and its
evaluation.
""",

    "P15": """#set page(paper: "a4", margin: 1in)

Three terms recur throughout the report: calibration, exploration, and
decoding. Calibration estimates how much a further action is worth,
exploration gathers additional information before acting, and decoding turns
the learned signal into the final answer.

The terms are introduced here so the rest of the document can rely on them.
""",

    "P16": """#set page(paper: "a4", margin: 1in)

The report demonstrates the basic text styles that a document may need. Each
style is applied to a short phrase so the reader can see how it looks in
context.

No special formatting appears in this draft; the content is plain prose.
""",

    "P17": """#set page(paper: "a4", margin: 1in)

This memo summarizes the current state of the project. The core pipeline is
complete, the benchmark is running, and a draft report is being written.

The next milestone is the full evaluation, and the relevant details are
available on the project page online.
""",

    "P20": """#set page(paper: "a4", margin: 1in)

This mini paper ties the basic structures together. It studies a simple
trade-off and reports a small comparison in both tabular and graphical form,
with an inline formula in the text and cross-references between the pieces.

The comparison covers two methods, and the numbers are collected over an
identical workload so the ordering is meaningful.
""",

    "P21": """#set page(paper: "a4", margin: 1in)

The experiments compare the proposed method against a baseline. The full
method set, the ablation, and the overall picture are presented below.

The calibrated method achieves the best scores throughout.
""",

    "P22": """#set page(paper: "a4", margin: 1in)

Prior work in calibration is extensive and has been examined from several
angles, including cost-aware design and tool use in agents.

The sources are collected at the end of the survey.
""",

    "P23": """#set page(paper: "a4", margin: 1in)

The sources for each method are collected below. The baseline follows a
standard recipe, and the other method uses a different design.

The details are discussed in the following section.
""",

    "P24": """#set page(paper: "a4", margin: 1in)

The calibrated approach was introduced in an earlier study and later refined
in follow-up work. A third line of work takes a different route. The idea is
standard in the field.
""",

    "P25": """#set page(paper: "a4", margin: 1in)

A guiding principle is often quoted, and the claim is examined in the body of
the note. The relevant entry points and helpers are described below.
""",

    "P26": """#set page(paper: "a4", margin: 1in)

The study combines a table, a figure, a citation, and a footnote into one
short paper. The setup and the comparison are described below, and the
numbers confirm the expected ordering.
""",

    "P27": """#set page(paper: "a4", margin: 1in)

The loss is computed during training and drives the objective of the model.
The training follows the reference implementation, and the scores are
reported below.

The results are summarized in the final section.
""",

    "P28": """#set page(paper: "a4", margin: 1in)

A principle is quoted below, and the claim is standard in the literature. The
sources per method are listed in a table in the full document.
""",

    "P29": """#set page(paper: "a4", margin: 1in)

The scores, the ablation, and the combined objective are presented below.
The ordering is consistent with prior results.
""",

    "P30": """#set page(paper: "a4", margin: 1in)

The study combines several structures into a single document. The setup is
described below, and the complete comparison is presented at the end.

The measurements cover two configurations, and the full comparison supports
the main claim of the study.
""",
}

# The 20-task paradigm this module covers (must match tasks.PARADIGM_TASKS_20).
COVERED_TASKS = list(NATIVE_TYPS.keys())