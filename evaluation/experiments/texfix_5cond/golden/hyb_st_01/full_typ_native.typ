#set page(paper: "a4")
#set heading(numbering: "1.")

#let seen = state("seen", ())
#let note(name) = {
  seen.update(s => s + (name,))
  context [Covered so far: #seen.get().join(", ").]
}

= Scope

The review covered the ingest path and the schedulers.

#note("Scope")

= Findings

Three faults were reproduced in the staging environment.

#note("Findings")

= Actions

Each fault has a named owner in the tracker at
#link("https://example.com/tracker").

#note("Actions")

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
