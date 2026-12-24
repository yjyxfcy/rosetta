#set document(
  title: "A Short Study",
  author: "Jane Doe",
)

#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

#align(center)[
  #text(size: 2em, weight: "bold")[A Short Study]

  #text(size: 1.2em)[Jane Doe]

  August 2026
]

 /* \maketitle */
#block(width: 100%, inset: 1em)[
  #align(center)[#text(weight: "bold")[Abstract]]

 This study combines a table, a figure, a citation, and a footnote.

]

== Setup

 The trade-off is introduced in \@smith2020#footnote[See the appendix

 of that paper for the derivation.]. We report a small comparison.

#figure(
  caption: [Scores of the two methods.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    [*Method*], [*Score*

 Baseline], [0.78

 Calibrated], [0.91],
)

] <tab-data>

 The results are listed in Table @tab-data.

#figure(
  [],
  caption: [The comparison in graphical form.],
) <fig-comp>

 Figure @fig-comp shows the same numbers as a plot.

== Discussion

 The numbers confirm the expected ordering.

= References

J. Smith. Cost-Aware Design. 2020.