#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Results

 The scores are in Table @tab-main and the ablation in Table

 @tab-abl. The combined objective is defined in Equation @eq-comb.

 $ s = x^(2) + alpha $ <eq-comb>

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

 The ordering is consistent with \@smith2020.

= References

J. Smith. Calibration Methods. 2020.