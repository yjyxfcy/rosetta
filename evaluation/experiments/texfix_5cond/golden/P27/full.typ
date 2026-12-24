#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Introduction

 The loss is computed as follows:

 $ L = x^(2) + alpha $ <eq-loss>

== Method

 The training uses `adam` and `cross-entropy`#footnote[Both

 defaults follow the reference implementation.]. The scores are in Table

 @tab-scores.

#figure(
  caption: [Model scores.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    [*Model*], [*Score*

 Baseline], [0.78

 _Proposed_], [0.91],
)

] <tab-scores>

== Discussion

 Equation @eq-loss drives the objective.