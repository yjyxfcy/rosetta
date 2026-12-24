#set document(
  title: "The Complete Study",
  author: "Jane Doe",
)

#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

#align(center)[
  #text(size: 2em, weight: "bold")[The Complete Study]

  #text(size: 1.2em)[Jane Doe]

  August 2026
]

 /* \maketitle */
#block(width: 100%, inset: 1em)[
  #align(center)[#text(weight: "bold")[Abstract]]

 This paper combines every structure: tables, a figure, tan equation,

 footnotes, citations, code, and a quotation.

]

== Introduction

 A principle is often quoted:

#quote(block: true)[

 Measure the tool before you trust the agent with it \@smith2020.

]

 The setup runs with `uv run experiment`#footnote[See the project

 README\@jones2019.].

== Results

 The main scores are in Table @tab-main, the ablation in Table

 @tab-abl, and the overview in Figure @fig-overview. The objective

 is defined in Equation @eq-obj#footnote[The derivation appears in the

 appendix.].

 $ s = x^(2) + alpha $ <eq-obj>

#figure(
  caption: [Main scores.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    [*Model*], [*Score*

 Baseline], [0.78

 Calibrated], [0.91],
)

] <tab-main>

#figure(
  caption: [Ablation scores.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    [*Config*], [*Score*

 base], [0.80

 full], [0.91],
)

] <tab-abl>

#figure(
  [],
  caption: [Overview plot.],
) <fig-overview>

== Discussion

 The ordering matches earlier work \@lee2021#footnote[See also the

 survey \@gamma2023.]. The complete picture supports the claim.

= References

J. Smith. Cost Principles. 2020.
A. Jones. Project Notes. 2019.
K. Lee. Learning Systems. 2021.
G. Gamma. A Survey. 2023.