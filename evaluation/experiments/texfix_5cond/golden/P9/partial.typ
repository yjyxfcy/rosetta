#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

 The study is organized as a sequence of preparation and evaluation steps. The

 preparation involves normalizing the raw records and splitting them into

 training and test sets. The evaluation then runs the calibrated pipeline and

 compares it against the baseline, collecting a numeric score for each method.

 All steps are run in the same fixed order for every repetition, and the scores

 are averaged across the repetitions before reporting.