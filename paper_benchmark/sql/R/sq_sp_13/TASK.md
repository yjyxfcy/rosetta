### Database schema
Table: car_makers
  - Id: INTEGER
  - Maker: TEXT
  - FullName: TEXT
  - Country: TEXT
Table: car_names
  - MakeId: INTEGER
  - Model: TEXT
  - Make: TEXT
Table: cars_data
  - Id: INTEGER
  - MPG: TEXT
  - Cylinders: INTEGER
  - Edispl: REAL
  - Horsepower: TEXT
  - Weight: INTEGER
  - Accelerate: REAL
  - Year: INTEGER
Table: continents
  - ContId: INTEGER
  - Continent: TEXT
Table: countries
  - CountryId: INTEGER
  - CountryName: TEXT
  - Continent: INTEGER
Table: model_list
  - ModelId: INTEGER
  - Maker: INTEGER
  - Model: TEXT

### Task
How many car makers are there in each continent? List the continent name and the count.

Write the single query that answers the task above.

Local SQLite database: car_1.db
