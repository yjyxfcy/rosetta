#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

 This short note develops a self-contained analysis of cost-aware exploration:

 tan agent with a limited budget must decide how often to gather new information

 rather than act on what it already knows. We study how much exploration is

 worthwhile when every additional piece of information has a cost.

 The core argument is that a small, well-calibrated amount of exploration is

 almost always worth its cost, while open-ended exploration quickly consumes

 the budget and leaves too little for acting. A simple rule of thumb follows

 from this trade-off and is illustrated on a small example.

 The note closes with a short discussion of limitations and possible extensions.