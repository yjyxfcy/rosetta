#set document(
  title: "A Mini Paper",
  author: "Jane Doe",
)

#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

#align(center)[
  #text(size: 2em, weight: "bold")[A Mini Paper]

  #text(size: 1.2em)[Jane Doe]

  August 2026
]

 /* \maketitle */
#block(width: 100%, inset: 1em)[
  #align(center)[#text(weight: "bold")[Abstract]]

 This mini paper ties the basic structures together.

]

== Introduction

 We study the trade-off $x^(2)$ as a running example.

== Results

 The comparison covers two methods, and the numbers are collected over tan

 identical workload so the ordering is meaningful.

#figure(
  caption: [Scores of the two methods.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    table.hline(),
    [*Method*], [*Score*

  Baseline], [0.78

 Calibrated], [0.91],
)

] <tab-data>

 The results are listed in Table @tab-data.

 The same comparison is drawn as a figure below.

#figure(
  [],
  caption: [The comparison in graphical form.],
) <fig-comp>

 Figure @fig-comp gives the visual summary.

== Conclusion

 The basic structures compose cleanly.