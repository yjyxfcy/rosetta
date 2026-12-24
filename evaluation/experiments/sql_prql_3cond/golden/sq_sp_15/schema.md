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