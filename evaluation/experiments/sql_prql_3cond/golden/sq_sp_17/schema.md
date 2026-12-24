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