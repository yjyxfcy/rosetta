#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

#show outline.entry: it => {
  strong(it.element.body)
  [ (p. ]
  context text[#it.element.location().page()]
  [)]
}

#outline()

= Scope

#quote(block: true)[
Costs fell for the third quarter running, and no region regressed.
]

Total revenue follows the model
$ R = p q $ <eq-revenue>
and the identity in Equation @eq-revenue is used throughout. The review
is #smallcaps[provisional] until the auditors sign off.

= Measurement

// <<GAP>>
#table(
  columns: 3,
  table.hline(),
  [Region], [Units], [Revenue],
  table.hline(),
  [North], [120], [4800],
  [South], [90], [3600],
  table.cell(colspan: 3)[Total: 210 units],
  table.hline(),
)
// <<ENDGAP>>
