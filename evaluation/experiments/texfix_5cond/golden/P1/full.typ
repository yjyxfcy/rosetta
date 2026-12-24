#set document(
  title: "Cost-Aware Exploration in LLM Agents",
  author: "Jane Doe",
)

#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

#align(center)[
  #text(size: 2em, weight: "bold")[Cost-Aware Exploration in LLM Agents]

  #text(size: 1.2em)[Jane Doe]

  August 2026
]

 /* \maketitle */
#block(width: 100%, inset: 1em)[
  #align(center)[#text(weight: "bold")[Abstract]]

 This paper studies when agents should spend tokens on more information.

]

== Introduction

 Language-model agents must balance exploration and exploitation.

== Methodology

 We propose a calibration step that estimates the value of further tool calls.

== Conclusion

 Cost-aware calibration reduces unnecessary exploration.