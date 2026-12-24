### Database schema
Table: battle
  - id: INT
  - name: TEXT
  - date: TEXT
  - bulgarian_commander: TEXT
  - latin_commander: TEXT
  - result: TEXT
Table: death
  - caused_by_ship_id: INT
  - id: INT
  - note: TEXT
  - killed: INT
  - injured: INT
Table: ship
  - lost_in_battle: INT
  - id: INT
  - name: TEXT
  - tonnage: TEXT
  - ship_type: TEXT
  - location: TEXT
  - disposition_of_ship: TEXT

### Task
List the name and tonnage of the ships, ordered by name in descending alphabetical order.

Write the single query that answers the task above.

Local SQLite database: battle_death.db
