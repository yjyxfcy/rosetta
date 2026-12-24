### Database schema
Table: concert
  - concert_ID: INT
  - concert_Name: TEXT
  - Theme: TEXT
  - Stadium_ID: TEXT
  - Year: TEXT
Table: singer
  - Singer_ID: INT
  - Name: TEXT
  - Country: TEXT
  - Song_Name: TEXT
  - Song_release_year: TEXT
  - Age: INT
  - Is_male: bool
Table: singer_in_concert
  - concert_ID: INT
  - Singer_ID: TEXT
Table: stadium
  - Stadium_ID: INT
  - Location: TEXT
  - Name: TEXT
  - Capacity: INT
  - Highest: INT
  - Lowest: INT
  - Average: INT

### Task
What are all distinct countries where singers above age 20 are from?

Write the single query that answers the task above.

Local SQLite database: concert_singer.db
