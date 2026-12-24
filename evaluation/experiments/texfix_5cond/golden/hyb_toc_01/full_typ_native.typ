#set page(paper: "a4")
#set heading(numbering: "1.")

#show outline.entry: it => {
  it.element.body
  [ --- ]
  context text(fill: red, weight: "bold")[#it.element.location().page()]
}

#outline()

= Overview

This report summarises the third quarter. The full dataset is published at
#link("https://example.com/q3").#footnote[Figures are provisional.]

= Findings

The review produced three findings:
+ Revenue rose in every region.
  - The northern region grew fastest.
+ Costs stayed flat.

= Data

The table below lists unit sales by region.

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
