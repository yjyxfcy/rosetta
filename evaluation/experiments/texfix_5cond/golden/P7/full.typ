#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Results

 The measurements are summarized in the table below.

#figure(
  caption: [Accuracy and latency of the three methods.],
)[
#table(
    columns: (auto, auto, auto),
    align: (left, center, center),
    table.hline(),
    [*Method*], [*Accuracy*], [*Latency*

  Baseline], [78%], [1.2s

 Calibrated], [91%], [1.4s

 Exploration], [86%], [2.0s],
)

] <tab-results>

 As Table @tab-results shows, the calibrated method has the best accuracy.