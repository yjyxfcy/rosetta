### Data files
- `servers.json` — JSON array of objects with keys host, cpu, mem, disk, status, region. Example
  `{"host":"web-01","cpu":45,"mem":72,"disk":58,"status":"ok","region":"us-east"}`

### Task
From servers.json, list the host and cpu load of every server whose status is ok, as 'host cpu' pairs, first 5 only.

Write one script that answers the task above.
