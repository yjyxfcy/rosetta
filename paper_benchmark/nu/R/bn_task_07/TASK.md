### Data files
- `access.log` — one web request per line, space-separated: IP user_identity user [timestamp] "METHOD /path PROTO" status bytes. Example
  `192.168.1.1 - - [01/Jun/2024:10:00:00 +0000] "GET /index.html HTTP/1.1" 200 1024`

### Task
Print the first 5 distinct client IP addresses from access.log, in alphabetical order.

Write one script that answers the task above.
