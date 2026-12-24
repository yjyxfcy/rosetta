#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Report

 The experiments compare the proposed method against a baseline. The full

 method set is shown in Table @tab-methods; the ablation appears in

 Table @tab-ablation, and the overall picture is drawn in Figure

 @fig-overview.

#figure(
  caption: [Methods and their scores.],
)[
#table(
    columns: (auto, auto, auto),
    align: (left, center, center),
    [*Method*], [*Accuracy*], [*Loss*

 Baseline], [0.78], [0.52

 Calibrated], [0.91], [0.31],
)

] <tab-methods>

#figure(
  caption: [Ablation of the calibration component.],
)[
#table(
    columns: (auto, auto),
    align: (left, center),
    [*Component*], [*Score*

 w/o calibration], [0.82

 with calibration], [0.91],
)

] <tab-ablation>

#figure(
  [],
  caption: [Overview of the accuracy and loss trade-off.],
) <fig-overview>

 The calibrated method wins on both tables, and the figure confirms it.