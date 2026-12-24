#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

 Let us describe the method and its setup here. The method proceeds in three

 stages: a preprocessing step, a learning step, and a decoding step. Each stage

 is explained below.

 The preprocessing step normalizes the raw input into a common representation so

 that later stages can share one format. The learning step then fits a compact

 model on the prepared data. Finally, the decoding step turns the model output

 into the final answer.

 The experiments confirm that every stage contributes to accuracy and that the

 pipeline behaves consistently across different input lengths.