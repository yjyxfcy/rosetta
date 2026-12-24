#set page(paper: "a4")
#set heading(numbering: "1.")

= Schema changes

The migration steps recorded by the deployment tool were:

Schema version bumped to 14.
Backfill job completed in six minutes.
Index rebuild finished without errors.

= Verification

Checks run after the migration were:

Row counts matched the source.
Checksums matched the source.
Replication lag returned to normal.

= Data
