#set page(paper: "a4")
#set heading(numbering: "1.")

#let ln = counter("line")
#let mark() = {
  ln.step()
  context [Line #ln.get().first() of #ln.final().first(): ]
}

= Schema changes

The migration steps recorded by the deployment tool were:

#mark() Schema version bumped to 14.
#mark() Backfill job completed in six minutes.
#mark() Index rebuild finished without errors.

= Verification

Checks run after the migration were:

#mark() Row counts matched the source.
#mark() Checksums matched the source.
#mark() Replication lag returned to normal.

= Data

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
