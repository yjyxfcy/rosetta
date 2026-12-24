"""Benchmark tasks: SQL (old tool) vs PRQL (new tool) vs SQL-through-compat.

25 tasks selected from Spider 1.0 (dev + small_bank_1/hr_1 from train for
the Expressions/derived category).  Every task passed the deterministic semantic
gate before any LLM: Exec(gold_sql) == Exec(gold_prql) and
Exec(gold_sql) == Exec(compat(gold_sql)).  Nested/compositional uses
multi-stage queries because PRQL 0.13 (and therefore the compat layer)
cannot express subqueries.
"""
from __future__ import annotations

CATEGORIES = [
    "SELECT/WHERE",
    "SELECT/WHERE",
    "SELECT/WHERE",
    "SELECT/WHERE",
    "JOIN",
    "JOIN",
    "JOIN",
    "JOIN",
    "JOIN",
    "Aggregation",
    "Aggregation",
    "Aggregation",
    "Aggregation",
    "Aggregation",
    "GROUP BY/HAVING",
    "GROUP BY/HAVING",
    "GROUP BY/HAVING",
    "ORDER BY/LIMIT",
    "ORDER BY/LIMIT",
    "ORDER BY/LIMIT",
    "Nested/compositional",
    "Nested/compositional",
    "Nested/compositional",
    "Expressions/derived",
    "Expressions/derived",
]
DIFFICULTIES = ["easy", "medium", "hard"]

# db id -> file name (relative to benchmark/databases/)
DATABASES = {
    "battle_death": "battle_death.db",
    "car_1": "car_1.db",
    "concert_singer": "concert_singer.db",
    "dog_kennels": "dog_kennels.db",
    "flight_2": "flight_2.db",
    "hr_1": "hr_1.db",
    "poker_player": "poker_player.db",
    "small_bank_1": "small_bank_1.db",
    "student_transcripts_tracking": "student_transcripts_tracking.db",
}

TASKS = [
    {
        "id": "sq_sp_01",
        "db": "dog_kennels",
        "category": "SELECT/WHERE",
        "difficulty": "easy",
        "question": "List the emails of the professionals who live in the state of Hawaii or the state of Wisconsin.",
        "gold_sql": (
            "SELECT email_address FROM Professionals WHERE state = 'Hawaii' OR state = 'Wisconsin'"
        ),
        "gold_prql": (
            "from Professionals\nfilter ((state == 'Hawaii') || (state == 'Wisconsin'))\nselect {email_address}"
        ),
    },
    {
        "id": "sq_sp_02",
        "db": "student_transcripts_tracking",
        "category": "SELECT/WHERE",
        "difficulty": "easy",
        "question": "What is the mobile phone number of the student named Timmothy Ward?",
        "gold_sql": (
            "SELECT cell_mobile_number FROM Students WHERE first_name = 'Timmothy' AND last_name = 'Ward'"
        ),
        "gold_prql": (
            "from Students\nfilter ((first_name == 'Timmothy') && (last_name == 'Ward'))\nselect {cell_mobile_number}"
        ),
    },
    {
        "id": "sq_sp_03",
        "db": "concert_singer",
        "category": "SELECT/WHERE",
        "difficulty": "easy",
        "question": "What are all distinct countries where singers above age 20 are from?",
        "gold_sql": (
            "SELECT DISTINCT country FROM singer WHERE age > 20"
        ),
        "gold_prql": (
            "from singer\nfilter (age > 20)\nselect {country}\ngroup {country} (aggregate {})"
        ),
    },
    {
        "id": "sq_sp_04",
        "db": "concert_singer",
        "category": "SELECT/WHERE",
        "difficulty": "easy",
        "question": "Show the location and name for all stadiums with a capacity between 5000 and 10000.",
        "gold_sql": (
            "SELECT LOCATION, name FROM stadium WHERE capacity BETWEEN 5000 AND 10000"
        ),
        "gold_prql": (
            "from stadium\nfilter (capacity >= 5000 && capacity <= 10000)\nselect {LOCATION, name}"
        ),
    },
    {
        "id": "sq_sp_05",
        "db": "battle_death",
        "category": "JOIN",
        "difficulty": "easy",
        "question": "What are the different ids and names of the battles that lost any 'Brig' type ships?",
        "gold_sql": (
            "SELECT DISTINCT T1.id, T1.name FROM battle AS T1 JOIN ship AS T2 ON T1.id = T2.lost_in_battle WHERE T2.ship_type = 'Brig'"
        ),
        "gold_prql": (
            "from battle\njoin ship ((battle.id == ship.lost_in_battle))\nfilter (ship.ship_type == 'Brig')\nselect {battle.id, battle.name}\ngroup {battle.id, battle.name} (aggregate {})"
        ),
    },
    {
        "id": "sq_sp_06",
        "db": "poker_player",
        "category": "JOIN",
        "difficulty": "easy",
        "question": "What are the names of the poker players?",
        "gold_sql": (
            "SELECT T1.Name FROM people AS T1 JOIN poker_player AS T2 ON T1.People_ID = T2.People_ID"
        ),
        "gold_prql": (
            "from people\njoin poker_player ((people.People_ID == poker_player.People_ID))\nselect {people.Name}"
        ),
    },
    {
        "id": "sq_sp_07",
        "db": "poker_player",
        "category": "JOIN",
        "difficulty": "medium",
        "question": "What are the names of the poker players whose earnings are higher than 300000?",
        "gold_sql": (
            "SELECT T1.Name FROM people AS T1 JOIN poker_player AS T2 ON T1.People_ID = T2.People_ID WHERE T2.Earnings > 300000"
        ),
        "gold_prql": (
            "from people\njoin poker_player ((people.People_ID == poker_player.People_ID))\nfilter (poker_player.Earnings > 300000)\nselect {people.Name}"
        ),
    },
    {
        "id": "sq_sp_08",
        "db": "dog_kennels",
        "category": "JOIN",
        "difficulty": "medium",
        "question": "Which dogs are owned by someone who lives in Virginia? List the owner's first name and the dog's name.",
        "gold_sql": (
            "SELECT T1.first_name, T2.name FROM Owners AS T1 JOIN Dogs AS T2 ON T1.owner_id = T2.owner_id WHERE T1.state = 'Virginia'"
        ),
        "gold_prql": (
            "from Owners\njoin Dogs ((Owners.owner_id == Dogs.owner_id))\nfilter (Owners.state == 'Virginia')\nselect {Owners.first_name, Dogs.name}"
        ),
    },
    {
        "id": "sq_sp_09",
        "db": "dog_kennels",
        "category": "JOIN",
        "difficulty": "medium",
        "question": "List the first name of all the professionals along with the description of the treatment they have done.",
        "gold_sql": (
            "SELECT DISTINCT T1.first_name, T3.treatment_type_description FROM professionals AS T1 JOIN Treatments AS T2 ON T1.professional_id = T2.professional_id JOIN Treatment_types AS T3 ON T2.treatment_type_code = T3.treatment_type_code"
        ),
        "gold_prql": (
            "from professionals\njoin Treatments ((professionals.professional_id == Treatments.professional_id))\njoin Treatment_types ((Treatments.treatment_type_code == Treatment_types.treatment_type_code))\nselect {professionals.first_name, Treatment_types.treatment_type_description}\ngroup {professionals.first_name, Treatment_types.treatment_type_description} (aggregate {})"
        ),
    },
    {
        "id": "sq_sp_10",
        "db": "concert_singer",
        "category": "Aggregation",
        "difficulty": "easy",
        "question": "What is the average, minimum, and maximum age of all singers from France?",
        "gold_sql": (
            "SELECT avg(age), min(age), max(age) FROM singer WHERE country = 'France'"
        ),
        "gold_prql": (
            "from singer\nfilter (country == 'France')\naggregate {_agg_0 = average age, _agg_1 = min age, _agg_2 = max age}"
        ),
    },
    {
        "id": "sq_sp_11",
        "db": "car_1",
        "category": "Aggregation",
        "difficulty": "easy",
        "question": "What is the average miles per gallon (mpg) of the cars with 4 cylinders?",
        "gold_sql": (
            "SELECT avg(mpg) FROM CARS_DATA WHERE Cylinders = 4"
        ),
        "gold_prql": (
            "from CARS_DATA\nfilter (Cylinders == 4)\naggregate {_agg_0 = average mpg}"
        ),
    },
    {
        "id": "sq_sp_12",
        "db": "dog_kennels",
        "category": "Aggregation",
        "difficulty": "easy",
        "question": "How many dogs went through any treatments?",
        "gold_sql": (
            "SELECT count(DISTINCT dog_id) FROM Treatments"
        ),
        "gold_prql": (
            "from Treatments\naggregate {_agg_0 = count_distinct dog_id}"
        ),
    },
    {
        "id": "sq_sp_13",
        "db": "car_1",
        "category": "Aggregation",
        "difficulty": "medium",
        "question": "How many car makers are there in each continent? List the continent name and the count.",
        "gold_sql": (
            "SELECT T1.Continent, count(*) FROM CONTINENTS AS T1 JOIN COUNTRIES AS T2 ON T1.ContId = T2.continent JOIN car_makers AS T3 ON T2.CountryId = T3.Country GROUP BY T1.Continent"
        ),
        "gold_prql": (
            "from CONTINENTS\njoin COUNTRIES ((CONTINENTS.ContId == COUNTRIES.continent))\njoin car_makers ((COUNTRIES.CountryId == car_makers.Country))\ngroup {CONTINENTS.Continent} (aggregate {_agg_1 = count this})\nselect {CONTINENTS.Continent, _agg_1}"
        ),
    },
    {
        "id": "sq_sp_14",
        "db": "poker_player",
        "category": "Aggregation",
        "difficulty": "medium",
        "question": "What are the different nationalities of people and the corresponding number of people from each nationality?",
        "gold_sql": (
            "SELECT Nationality, COUNT(*) FROM people GROUP BY Nationality"
        ),
        "gold_prql": (
            "from people\ngroup {Nationality} (aggregate {_agg_1 = count this})\nselect {Nationality, _agg_1}"
        ),
    },
    {
        "id": "sq_sp_15",
        "db": "flight_2",
        "category": "GROUP BY/HAVING",
        "difficulty": "medium",
        "question": "Find all airlines that have at least 10 flights.",
        "gold_sql": (
            "SELECT T1.Airline FROM AIRLINES AS T1 JOIN FLIGHTS AS T2 ON T1.uid = T2.Airline GROUP BY T1.Airline HAVING count(*) > 10"
        ),
        "gold_prql": (
            "from AIRLINES\njoin FLIGHTS ((AIRLINES.uid == FLIGHTS.Airline))\ngroup {AIRLINES.Airline} (aggregate {_hagg_0 = count this})\nfilter (_hagg_0 > 10)\nselect {AIRLINES.Airline}"
        ),
    },
    {
        "id": "sq_sp_16",
        "db": "poker_player",
        "category": "GROUP BY/HAVING",
        "difficulty": "medium",
        "question": "What are the nationalities that are shared by at least two people?",
        "gold_sql": (
            "SELECT Nationality FROM people GROUP BY Nationality HAVING COUNT(*) >= 2"
        ),
        "gold_prql": (
            "from people\ngroup {Nationality} (aggregate {_hagg_0 = count this})\nfilter (_hagg_0 >= 2)\nselect {Nationality}"
        ),
    },
    {
        "id": "sq_sp_17",
        "db": "car_1",
        "category": "GROUP BY/HAVING",
        "difficulty": "hard",
        "question": "How many countries have more than 2 car makers?",
        "gold_sql": (
            "select count(*) from countries as t1 join car_makers as t2 on t1.countryid = t2.country group by t1.countryid having count(*) > 2"
        ),
        "gold_prql": (
            "from countries\njoin car_makers ((countries.countryid == car_makers.country))\ngroup {countries.countryid} (aggregate {_agg_0 = count this})\nfilter (_agg_0 > 2)\nselect {_agg_0}"
        ),
    },
    {
        "id": "sq_sp_18",
        "db": "poker_player",
        "category": "ORDER BY/LIMIT",
        "difficulty": "easy",
        "question": "List the earnings of the poker players in descending order.",
        "gold_sql": (
            "SELECT Earnings FROM poker_player ORDER BY Earnings DESC"
        ),
        "gold_prql": (
            "from poker_player\nselect {Earnings}\nsort {-Earnings}"
        ),
    },
    {
        "id": "sq_sp_19",
        "db": "student_transcripts_tracking",
        "category": "ORDER BY/LIMIT",
        "difficulty": "easy",
        "question": "What is the last transcript release date?",
        "gold_sql": (
            "SELECT transcript_date FROM Transcripts ORDER BY transcript_date DESC LIMIT 1"
        ),
        "gold_prql": (
            "from Transcripts\nselect {transcript_date}\nsort {-transcript_date}\ntake 1"
        ),
    },
    {
        "id": "sq_sp_20",
        "db": "battle_death",
        "category": "ORDER BY/LIMIT",
        "difficulty": "easy",
        "question": "List the name and tonnage of the ships, ordered by name in descending alphabetical order.",
        "gold_sql": (
            "SELECT name, tonnage FROM ship ORDER BY name DESC"
        ),
        "gold_prql": (
            "from ship\nselect {name, tonnage}\nsort {-name}"
        ),
    },
    {
        "id": "sq_sp_21",
        "db": "dog_kennels",
        "category": "Nested/compositional",
        "difficulty": "hard",
        "question": "What is the name of the breed with the most dogs?",
        "gold_sql": (
            "SELECT T1.breed_name FROM Breeds AS T1 JOIN Dogs AS T2 ON T1.breed_code = T2.breed_code GROUP BY T1.breed_name ORDER BY count(*) DESC LIMIT 1"
        ),
        "gold_prql": (
            "from Breeds\njoin Dogs ((Breeds.breed_code == Dogs.breed_code))\ngroup {Breeds.breed_name} (aggregate {_sagg_0 = count this})\nsort {-_sagg_0}\ntake 1\nselect {Breeds.breed_name}"
        ),
    },
    {
        "id": "sq_sp_22",
        "db": "flight_2",
        "category": "Nested/compositional",
        "difficulty": "hard",
        "question": "Which city has the most number of arriving flights?",
        "gold_sql": (
            "SELECT T1.City FROM AIRPORTS AS T1 JOIN FLIGHTS AS T2 ON T1.AirportCode = T2.DestAirport GROUP BY T1.City ORDER BY count(*) DESC LIMIT 1"
        ),
        "gold_prql": (
            "from AIRPORTS\njoin FLIGHTS ((AIRPORTS.AirportCode == FLIGHTS.DestAirport))\ngroup {AIRPORTS.City} (aggregate {_sagg_0 = count this})\nsort {-_sagg_0}\ntake 1\nselect {AIRPORTS.City}"
        ),
    },
    {
        "id": "sq_sp_23",
        "db": "concert_singer",
        "category": "Nested/compositional",
        "difficulty": "medium",
        "question": "Which year has the most number of concerts?",
        "gold_sql": (
            "SELECT YEAR FROM concert GROUP BY YEAR ORDER BY count(*) DESC LIMIT 1"
        ),
        "gold_prql": (
            "from concert\ngroup {YEAR} (aggregate {_sagg_0 = count this})\nsort {-_sagg_0}\ntake 1\nselect {YEAR}"
        ),
    },
    {
        "id": "sq_sp_24",
        "db": "small_bank_1",
        "category": "Expressions/derived",
        "difficulty": "hard",
        "question": "Find the name and total checking and savings balance of the accounts whose savings balance is less than the checking balance.",
        "gold_sql": (
            "SELECT T1.name, T3.balance + T2.balance FROM accounts AS T1 JOIN checking AS T2 ON T1.custid = T2.custid JOIN savings AS T3 ON T1.custid = T3.custid WHERE T3.balance < T2.balance"
        ),
        "gold_prql": (
            "from accounts\njoin checking ((accounts.custid == checking.custid))\njoin savings ((accounts.custid == savings.custid))\nfilter (savings.balance < checking.balance)\nselect {accounts.name, _e_1 = (savings.balance + checking.balance)}"
        ),
    },
    {
        "id": "sq_sp_25",
        "db": "hr_1",
        "category": "Expressions/derived",
        "difficulty": "medium",
        "question": "Display the job title and the difference between the minimum and maximum salary for jobs whose maximum salary is between 12000 and 18000.",
        "gold_sql": (
            "SELECT job_title, max_salary - min_salary FROM jobs WHERE max_salary BETWEEN 12000 AND 18000"
        ),
        "gold_prql": (
            "from jobs\nfilter (max_salary >= 12000 && max_salary <= 18000)\nselect {job_title, _e_1 = (max_salary - min_salary)}"
        ),
    },
]

TASK_BY_ID = {t['id']: t for t in TASKS}
