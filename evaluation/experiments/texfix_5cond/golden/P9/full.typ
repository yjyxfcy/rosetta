#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Outline

 The study follows these steps:

  -  Prepare the data:

    -  normalize the raw records;

    -  split into training and test sets.

  -  Run the calibrated pipeline.

  -  Compare against the baseline.

 The evaluation runs in a fixed order:

  +  build the workspace;

  +  run the experiments;

  +  collect the scores.