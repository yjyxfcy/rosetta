#set page(paper: "a4")
#set heading(numbering: "1.")

#let part = counter("part")
#show heading.where(level: 1): it => {
  part.step()
  it
  context [ Part #part.get().first() of #part.final().first()]
}

= Baseline

The baseline pipeline processed 4.2 million records per hour.

= Upgrade

The upgrade moved the transform step onto the cluster.

= Rollout

The rollout ran region by region over two weeks.

= Data

The table below lists stage timings.

// <<GAP>>
#table(
  columns: 3,
  table.hline(),
  [Stage], [Records], [Minutes],
  table.hline(),
  [Extract], [120], [48],
  [Transform], [90], [36],
  table.cell(colspan: 3)[Total: 210 minutes],
  table.hline(),
)
// <<ENDGAP>>
