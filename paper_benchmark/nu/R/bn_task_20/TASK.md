### Data files
- `configs.json` — JSON array of objects with keys service, port, instances, health, dependencies. Example
  `{"service":"api-gateway","port":8080,"instances":3,"health":"ok","dependencies":["auth-svc","cache"]}`

### Task
From configs.json, list the service name and instance count of every service running at least 2 instances, as 'service count' pairs.

Write one script that answers the task above.
