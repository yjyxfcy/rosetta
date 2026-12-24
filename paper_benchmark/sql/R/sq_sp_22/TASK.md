### Database schema
Table: airlines
  - uid: INTEGER
  - Airline: TEXT
  - Abbreviation: TEXT
  - Country: TEXT
Table: airports
  - City: TEXT
  - AirportCode: TEXT
  - AirportName: TEXT
  - Country: TEXT
  - CountryAbbrev: TEXT
Table: flights
  - Airline: INTEGER
  - FlightNo: INTEGER
  - SourceAirport: TEXT
  - DestAirport: TEXT

### Task
Which city has the most number of arriving flights?

Write the single query that answers the task above.

Local SQLite database: flight_2.db
