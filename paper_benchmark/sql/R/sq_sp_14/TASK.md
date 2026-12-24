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
What are the different nationalities of people and the corresponding number of people from each nationality?

Write the single query that answers the task above.

Local SQLite database: poker_player.db
