#set page(paper: "a4")
#set heading(numbering: "1.")

#let item = counter("item")
#let mark(reset: false) = {
  if reset { item.update(0) }
  item.step()
  context [Item #item.get().first(): ]
}

= Decisions

The minutes record the following decisions:

#mark(reset: true) Adopt the new retry policy.
#mark() Defer the storage migration to next quarter.

= Follow-ups

The owner of each follow-up is recorded in the tracker at
#link("https://example.com/tracker").

#mark(reset: true) Confirm the rollback window with operations.
#mark() Publish the revised runbook.
#mark() Schedule the load test.

= Costs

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
