### Database schema
Table: ACCOUNTS
  - custid: BIGINT
  - name: VARCHAR(64)
Table: CHECKING
  - custid: BIGINT
  - balance: FLOAT
Table: SAVINGS
  - custid: BIGINT
  - balance: FLOAT

### Task
Find the name and total checking and savings balance of the accounts whose savings balance is less than the checking balance.

Write the single query that answers the task above.

Local SQLite database: small_bank_1.db
