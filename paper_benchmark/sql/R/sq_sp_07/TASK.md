### Database schema
Table: people
  - People_ID: INT
  - Nationality: TEXT
  - Name: TEXT
  - Birth_Date: TEXT
  - Height: REAL
Table: poker_player
  - Poker_Player_ID: INT
  - People_ID: INT
  - Final_Table_Made: REAL
  - Best_Finish: REAL
  - Money_Rank: REAL
  - Earnings: REAL

### Task
What are the names of the poker players whose earnings are higher than 300000?

Write the single query that answers the task above.

Local SQLite database: poker_player.db
