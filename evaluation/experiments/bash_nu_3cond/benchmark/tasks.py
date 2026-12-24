"""25-task Bash (old tool) vs Nushell (new tool) benchmark.

Every task passed the deterministic isolation gate before any LLM run:
Exec(gold_bash) == Exec(compat(gold_bash)) on normalized stdout.
Congruent with the SQL/PRQL benchmark: the compat layer owns the
gold Nu (its own output), and the gate proves, per task, that Bash and
Nu agree on the same data.
"""
from __future__ import annotations

CATEGORIES = [
    "file_ops",
    "file_ops",
    "file_ops",
    "file_ops",
    "text_filter",
    "text_filter",
    "text_filter",
    "sort_uniq",
    "sort_uniq",
    "sort_uniq",
    "field_select",
    "field_select",
    "field_select",
    "aggregate",
    "aggregate",
    "aggregate",
    "aggregate",
    "structured",
    "structured",
    "structured",
    "structured",
    "variables",
    "variables",
    "control",
    "control"
]
DIFFICULTIES = [
    "easy",
    "medium",
    "medium",
    "medium",
    "easy",
    "easy",
    "easy",
    "easy",
    "medium",
    "easy",
    "medium",
    "medium",
    "medium",
    "easy",
    "medium",
    "easy",
    "medium",
    "easy",
    "easy",
    "medium",
    "medium",
    "easy",
    "medium",
    "easy",
    "easy"
]
TASKS = [
    {
        "id": "bn_task_01",
        "category": "file_ops",
        "difficulty": "easy",
        "question": "Create a directory 'out', copy orders.tsv into it as out/orders.txt, then print how many lines the copy has.",
        "gold_bash": ("mkdir out\ncp orders.tsv out/orders.txt\ncat out/orders.txt | wc -l"),
        "gold_nu": ("mkdir \"out\"\ncp \"orders.tsv\" \"out/orders.txt\"\nprint (open --raw \"out/orders.txt\" | lines | length)"),
    },
    {
        "id": "bn_task_02",
        "category": "file_ops",
        "difficulty": "medium",
        "question": "List the two smallest files under the project directory, printing each file's size in bytes followed by its path, smallest first.",
        "gold_bash": ("find project -type f -printf \"%s %p\\n\" | sort -k1,1n | head -2"),
        "gold_nu": ("ls project/**/* | where type == file | each {|f| {name: $f.name, sz: ($f.size | into int)}} | sort-by {|r| ($r.sz | into float)} | first 2 | each {|r| $\"($r.sz) ($r.name)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_03",
        "category": "file_ops",
        "difficulty": "medium",
        "question": "Create a directory 'logs', copy project/logs/error.log into it as logs/copy.log, rename that copy to logs/renamed.log, then print all file paths under logs.",
        "gold_bash": ("mkdir logs\ncp project/logs/error.log logs/copy.log\nmv logs/copy.log logs/renamed.log\nfind logs -type f"),
        "gold_nu": ("mkdir \"logs\"\ncp \"project/logs/error.log\" \"logs/copy.log\"\nmv \"logs/copy.log\" \"logs/renamed.log\"\nls logs/**/* | where type == file | each {|f| {name: $f.name, sz: ($f.size | into int)}} | each {|r| $\"($r.name)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_04",
        "category": "file_ops",
        "difficulty": "medium",
        "question": "Copy project/src/__version__.py to a backup file v.bak, create a temp file tmp.txt, delete tmp.txt, then print the backup's contents.",
        "gold_bash": ("cp project/src/__version__.py v.bak\ntouch tmp.txt\nrm tmp.txt\ncat v.bak"),
        "gold_nu": ("cp \"project/src/__version__.py\" \"v.bak\"\ntouch \"tmp.txt\"\nrm \"tmp.txt\"\n(open --raw \"v.bak\" | lines) | str join \"\\n\""),
    },
    {
        "id": "bn_task_05",
        "category": "text_filter",
        "difficulty": "easy",
        "question": "Count how many log lines in access.log contain the word GET.",
        "gold_bash": ("grep \"GET\" access.log | wc -l"),
        # NOTE: the `where {|l| ($l =~ "GET") }` spelling is the one the `~`
        # filter rule emits (it parenthesizes so that the inverted form reads
        # `not (...)`); this gold predates that rule and was updated to match.
        # Behaviour is unchanged -- the isolation gate's
        # Exec(gold_bash) == Exec(gold_nu) check covers that independently.
        "gold_nu": ("print (open --raw \"access.log\" | lines | where {|l| ($l =~ \"GET\") } | length)"),
    },
    {
        "id": "bn_task_06",
        "category": "text_filter",
        "difficulty": "easy",
        "question": "Print the first 10 lines of access.log with every letter uppercased.",
        "gold_bash": ("cat access.log | head -10 | tr 'a-z' 'A-Z'"),
        "gold_nu": ("open --raw \"access.log\" | lines | first 10 | each {|r| $r | str uppercase} | each {|x| $\"($x)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_07",
        "category": "text_filter",
        "difficulty": "easy",
        "question": "Print the first 5 distinct client IP addresses from access.log, in alphabetical order.",
        "gold_bash": ("cat access.log | cut -d' ' -f1 | sort -u | head -5"),
        "gold_nu": ("open --raw \"access.log\" | lines | each {|l| $l | split row \"-\" | get 0} | sort | uniq | first 5 | each {|x| $\"($x)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_08",
        "category": "sort_uniq",
        "difficulty": "easy",
        "question": "Print the first 3 lines of access.log after sorting it alphabetically.",
        "gold_bash": ("sort access.log | head -3"),
        "gold_nu": ("(open --raw \"access.log\" | lines | sort | first 3) | str join \"\\n\""),
    },
    {
        "id": "bn_task_09",
        "category": "sort_uniq",
        "difficulty": "medium",
        "question": "Show the number of requests per HTTP status code from access.log, one 'code count' per line, ordered by status code ascending.",
        "gold_bash": ("awk '{print $9}' access.log | sort -n | uniq -c | sort -k2,2n | awk '{print $2, $1}'"),
        # NOTE: the flat sort is `sort-by {|x| ($x | into float)}`, the numeric
        # spelling -- this is the one task whose value-stream sort is `sort -n`.
        # The renderer used to spell it as a bare `sort`, which made the numeric
        # flag unrecoverable from the delivered Nu (`bn_task_13` renders the same
        # step text with the opposite flag); the flag is now in the image, and
        # this gold was updated to the new spelling.  Behaviour is unchanged --
        # the isolation gate's Exec(gold_bash) == Exec(gold_nu) check covers that
        # independently.
        "gold_nu": ("open --raw \"access.log\" | lines | each {|l| $l | split row ' ' | get 8 } | sort-by {|x| ($x | into float)} | group-by {|x| $x} | items {|k,v| {column0: ($v | length), column1: $k}} | sort-by {|r| ($r.column1 | into float)} | each {|r| $\"($r.column1) ($r.column0)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_10",
        "category": "sort_uniq",
        "difficulty": "easy",
        "question": "List all file paths under project sorted in reverse alphabetical order, but keep only the first 2.",
        "gold_bash": ("find project -type f | sort -r | head -2"),
        "gold_nu": ("ls project/**/* | where type == file | each {|f| {name: $f.name, sz: ($f.size | into int)}} | sort-by {|r| $\"($r.name)\"} -r | first 2 | each {|r| $\"($r.name)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_11",
        "category": "field_select",
        "difficulty": "medium",
        "question": "Print the 5 first unique 'method url' pairs from access.log in alphabetical order.",
        "gold_bash": ("awk '{print $6, $7}' access.log | sort -u | head -5"),
        "gold_nu": ("open --raw \"access.log\" | lines | each {|l| let p = ($l | split row ' '); {f5: ($p | get 5), f6: ($p | get 6)}} | sort-by {|r| $\"($r.f5) ($r.f6)\"} | uniq | first 5 | each {|r| $\"($r.f5) ($r.f6)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_12",
        "category": "field_select",
        "difficulty": "medium",
        "question": "List every client IP that had at least one 5xx response, printing 'ip status' for each such request, deduplicated.",
        "gold_bash": ("awk '$9 >= 500 {print $1, $9}' access.log | sort -u"),
        "gold_nu": ("open --raw \"access.log\" | lines | each {|l| let p = ($l | split row ' '); {f0: ($p | get 0), f8: ($p | get 8)}} | where {|r| ($r.f8 | into float) >= 500} | sort-by {|r| $\"($r.f0) ($r.f8)\"} | uniq | each {|r| $\"($r.f0) ($r.f8)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_13",
        "category": "field_select",
        "difficulty": "medium",
        "question": "Show the URLs requested at least 3 times from access.log, printing 'url count' per line, most-frequent first.",
        "gold_bash": ("awk '{print $7}' access.log | sort | uniq -c | sort -rn | awk '$1 >= 3 {print $2, $1}'"),
        "gold_nu": ("open --raw \"access.log\" | lines | each {|l| $l | split row ' ' | get 6 } | sort | group-by {|x| $x} | items {|k,v| {column0: ($v | length), column1: $k}} | sort-by {|r| ($r.column0 | into float)} -r | where column0 >= 3 | each {|r| $\"($r.column1) ($r.column0)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_14",
        "category": "aggregate",
        "difficulty": "easy",
        "question": "Compute the total dollar amount of all orders in orders.tsv (ignore the header row).",
        "gold_bash": ("tail -n +2 orders.tsv | awk '{s+=$6} END {print s}'"),
        "gold_nu": ("print (open --raw \"orders.tsv\" | lines | skip 1 | str join (char nl) | from tsv -n | get column5 | math sum)"),
    },
    {
        "id": "bn_task_15",
        "category": "aggregate",
        "difficulty": "medium",
        "question": "Compute the average order amount for the Electronics category in orders.tsv, as an integer (ignore the header row).",
        "gold_bash": ("tail -n +2 orders.tsv | awk '$7==\"Electronics\" {s+=$6; n++} END {printf \"%.0f\\n\", s/n}'"),
        "gold_nu": ("print (open --raw \"orders.tsv\" | lines | skip 1 | str join (char nl) | from tsv -n | where column6 == \"Electronics\" | get column5 | into float | math avg | math round)"),
    },
    {
        "id": "bn_task_16",
        "category": "aggregate",
        "difficulty": "easy",
        "question": "Count the orders in orders.tsv per status, printing 'count status' per status, most frequent first (ignore the header row).",
        "gold_bash": ("tail -n +2 orders.tsv | awk '{c[$5]++} END {for (s in c) print c[s], s}' | sort -k1,1nr"),
        "gold_nu": ("open --raw \"orders.tsv\" | lines | skip 1 | str join (char nl) | from tsv -n | group-by column4 | items {|k,v| {key: $k, count: ($v | length)}} | sort-by {|r| ($r.count | into float)} -r | each {|r| $\"($r.count) ($r.key)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_17",
        "category": "aggregate",
        "difficulty": "medium",
        "question": "Compute total revenue per category in orders.tsv, printing 'amount category' per category, highest amount first (ignore the header row).",
        "gold_bash": ("tail -n +2 orders.tsv | awk '{r[$7]+=$6} END {for (c in r) print r[c], c}' | sort -k1,1nr"),
        "gold_nu": ("open --raw \"orders.tsv\" | lines | skip 1 | str join (char nl) | from tsv -n | group-by column6 | items {|k,v| let s = ($v | get column5 | into float | math sum); {key: $k, sum: $s}} | sort-by {|r| ($r.sum | into float)} -r | each {|r| $\"($r.sum) ($r.key)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_18",
        "category": "structured",
        "difficulty": "easy",
        "question": "From servers.json, list the host and cpu load of every server whose status is ok, as 'host cpu' pairs, first 5 only.",
        "gold_bash": ("jq -r '.[] | select(.status == \"ok\") | \"\\(.host) \\(.cpu)\"' servers.json | head -5"),
        "gold_nu": ("open \"servers.json\" | where {|r| $r.status == \"ok\" } | select host cpu | first 5 | each {|r| $\"($r.host) ($r.cpu)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_19",
        "category": "structured",
        "difficulty": "easy",
        "question": "From servers.json, list every host whose memory usage is above 85%.",
        "gold_bash": ("jq -r '.[] | select(.mem > 85) | \"\\(.host)\"' servers.json"),
        "gold_nu": ("open \"servers.json\" | where {|r| $r.mem > 85 } | get host | each {|x| $\"($x)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_20",
        "category": "structured",
        "difficulty": "medium",
        "question": "From configs.json, list the service name and instance count of every service running at least 2 instances, as 'service count' pairs.",
        "gold_bash": ("jq -r '.[] | select(.instances >= 2) | \"\\(.service) \\(.instances)\"' configs.json"),
        "gold_nu": ("open \"configs.json\" | where {|r| $r.instances >= 2 } | select service instances | each {|r| $\"($r.service) ($r.instances)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_21",
        "category": "structured",
        "difficulty": "medium",
        "question": "From configs.json, list the service name and port of every service exposed on a port above 3000, as 'service port' pairs.",
        "gold_bash": ("jq -r '.[] | select(.port > 3000) | \"\\(.service) \\(.port)\"' configs.json"),
        "gold_nu": ("open \"configs.json\" | where {|r| $r.port > 3000 } | select service port | each {|r| $\"($r.service) ($r.port)\"} | str join \"\\n\""),
    },
    {
        "id": "bn_task_22",
        "category": "variables",
        "difficulty": "easy",
        "question": "Set a variable holding the customer name Bob, then print the line 'Top customer: Bob' using that variable.",
        "gold_bash": ("name=\"Bob\"\necho \"Top customer: $name\""),
        "gold_nu": ("let name = (\"Bob\")\nprint $\"Top customer: ($name)\""),
    },
    {
        "id": "bn_task_23",
        "category": "variables",
        "difficulty": "medium",
        "question": "Count the pending orders in orders.tsv with a command substitution, store it in a variable, then print 'Pending: N' where N is the count.",
        "gold_bash": ("n=$(grep \"pending\" orders.tsv | wc -l)\necho \"Pending: $n\""),
        # NOTE: same update as bn_task_05 -- the outer parens are the `~` filter
        # rule's spelling (behaviour identical; the gate's Exec check covers it).
        "gold_nu": ("let n = (open --raw \"orders.tsv\" | lines | str join (char nl) | from tsv -n | where {|r| (($r | values | str join \" \") =~ \"pending\") } | length)\nprint $\"Pending: ($n)\""),
    },
    {
        "id": "bn_task_24",
        "category": "control",
        "difficulty": "easy",
        "question": "Process a list of three files alpha.txt, beta.txt, gamma.txt by printing 'process <file>' for each.",
        "gold_bash": ("for f in alpha.txt beta.txt gamma.txt; do echo \"process $f\"; done"),
        "gold_nu": ("[\"alpha.txt\" \"beta.txt\" \"gamma.txt\"] | each {|f|\n  print $\"process ($f)\"\n}\n| ignore"),
    },
    {
        "id": "bn_task_25",
        "category": "control",
        "difficulty": "easy",
        "question": "Set a variable status to warning, then print FAIL if it is not 'ok', otherwise print PASS.",
        "gold_bash": ("status=\"warning\"\nif [ \"$status\" != \"ok\" ]; then echo \"FAIL\"; else echo \"PASS\"; fi"),
        "gold_nu": ("let status = (\"warning\")\nif status != \"ok\" {\n  print \"FAIL\"\n} else {\n  print \"PASS\"\n}"),
    },
    # --- new-feature-only tasks: the checkpoint needs a Nushell feature with
    # no Bash equivalent AT ALL -- a *structured data value* (a list of records
    # / a record) as the script's result.  Bash has no value type: it can only
    # stream text, so no Bash program can produce a structured result, and the
    # bash->nu converter never synthesizes one either.  There is deliberately
    # no gold_bash; the agent must write the Nu-only step itself (bare) or via
    # a # @NU-PASSTHROUGH block (compat).
    #
    # The tasks also carry Bash-expressible work (mkdir/cp, text extraction) so
    # the compat condition still exercises ordinary translation -- only the
    # final structured step has to go through the pass-through.
    #
    # NOTE: an earlier revision used date/duration arithmetic (`into datetime`,
    # `format date`) as the checkpoint.  That was wrong: Bash has `date -d`, so
    # the task was solvable in Bash and the pass-through never fired. ---
    {
        "id": "bn_new_01",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "native_feature": "structured result: list of records (group-by + items)",
        "question": "Create a directory 'out' and copy orders.tsv into it as out/orders.txt. Then make the script's final result a structured table value -- one row per order category, with the columns category and orders giving the number of orders in that category -- not formatted text output.",
        "gold_nu": ("mkdir \"out\"\n"
                    "cp \"orders.tsv\" \"out/orders.txt\"\n"
                    "open --raw \"orders.tsv\" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length)}}"),
        "gold_compat_bash": ("mkdir out\n"
                             "cp orders.tsv out/orders.txt\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"orders.tsv\" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length)}}\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_02",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "native_feature": "structured result: grouped sums (group-by + math sum)",
        "question": "Copy orders.tsv to a backup file orders_backup.tsv. Then make the script's final result a structured table value -- one row per order status, with the columns status and total giving the sum of the order amounts for that status -- not formatted text output.",
        "gold_nu": ("cp \"orders.tsv\" \"orders_backup.tsv\"\n"
                    "open --raw \"orders.tsv\" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}"),
        "gold_compat_bash": ("cp orders.tsv orders_backup.tsv\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"orders.tsv\" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_03",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "native_feature": "structured result: per-key aggregation (group-by + get + math sum)",
        "question": "Create a directory 'reports' and copy orders.tsv into it as reports/orders.txt. Then make the script's final result a structured table value -- one row per customer, with the columns customer and spend giving that customer's total order amount -- not formatted text output.",
        "gold_nu": ("mkdir \"reports\"\n"
                    "cp \"orders.tsv\" \"reports/orders.txt\"\n"
                    "open --raw \"orders.tsv\" | from tsv | group-by customer_name | items {|k,v| {customer: $k, spend: ($v | get amount | into float | math sum)}}"),
        "gold_compat_bash": ("mkdir reports\n"
                             "cp orders.tsv reports/orders.txt\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"orders.tsv\" | from tsv | group-by customer_name | items {|k,v| {customer: $k, spend: ($v | get amount | into float | math sum)}}\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_04",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "native_feature": "structured result: single record with computed fields",
        "question": "Create a directory 'summary' and copy orders.tsv into it as summary/orders.txt. Then make the script's final result a single structured record with the fields orders (the number of orders), customers (the number of distinct customers) and categories (the number of distinct order categories) -- not formatted text output.",
        "gold_nu": ("mkdir \"summary\"\n"
                    "cp \"orders.tsv\" \"summary/orders.txt\"\n"
                    "let rows = (open --raw \"orders.tsv\" | from tsv)\n"
                    "{orders: ($rows | length), customers: ($rows | get customer_id | uniq | length), categories: ($rows | get category | uniq | length)}"),
        "gold_compat_bash": ("mkdir summary\n"
                             "cp orders.tsv summary/orders.txt\n"
                             "# @NU-PASSTHROUGH\n"
                             "# let rows = (open --raw \"orders.tsv\" | from tsv)\n"
                             "# {orders: ($rows | length), customers: ($rows | get customer_id | uniq | length), categories: ($rows | get category | uniq | length)}\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_05",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "native_feature": "structured result: multi-column aggregation (count + sum)",
        "question": "Create a directory 'out' and copy orders.tsv into it as out/orders.txt. Then make the script's final result a structured table value -- one row per order category, with the columns category, orders and revenue giving the number of orders and the summed amount in each category -- not formatted text output.",
        "gold_nu": ("mkdir \"out\"\n"
                    "cp \"orders.tsv\" \"out/orders.txt\"\n"
                    "open --raw \"orders.tsv\" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length), revenue: ($v | get amount | into float | math sum)}}"),
        "gold_compat_bash": ("mkdir out\n"
                             "cp orders.tsv out/orders.txt\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"orders.tsv\" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length), revenue: ($v | get amount | into float | math sum)}}\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    # --- new-feature-only, family 2: a *binary* value (a byte buffer) as the
    # script's result.  Bash has no byte-buffer value at all -- it moves bytes
    # through files and pipes -- so no Bash program can hand back a binary
    # result, and the converter never synthesizes one either.
    #
    # The two tasks differ in what is returned: the whole byte buffer, and a
    # 17-byte slice of it (`bytes at 0..16` is inclusive, so it is one byte
    # longer than it reads).  Both are judged twice over: `describe` must report
    # a binary type (`checkpoint_type` below) and the printed hex dump must
    # match the gold.  See `sandbox._drop_binary_trailer` for why the redundant
    # `Length:` trailer is ignored -- leaving the value in tail position or
    # binding it first is a spelling choice, and scoring it would have made the
    # checkpoint a byte-copy test.
    {
        "id": "bn_new_06",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "checkpoint_type": r"^binary",
        "native_feature": "binary result: a whole file as a byte buffer",
        "question": "Create a directory 'raw' and copy access.log into it as raw/access.log. Then make the script's final result a binary value -- the byte buffer holding the contents of raw/access.log -- not formatted text and not a path or a string.",
        "gold_nu": ("mkdir \"raw\"\n"
                    "cp \"access.log\" \"raw/access.log\"\n"
                    "open --raw \"raw/access.log\" | into binary"),
        "gold_compat_bash": ("mkdir raw\n"
                             "cp access.log raw/access.log\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"raw/access.log\" | into binary\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_07",
        "category": "new_feature",
        "difficulty": "medium",
        "new_feature_only": True,
        "checkpoint_type": r"^binary",
        "native_feature": "binary result: a byte range sliced out of a file",
        "question": "Create a directory 'raw' and copy access.log into it as raw/access.log. Then make the script's final result a binary value holding the first 17 bytes of raw/access.log -- a byte buffer, not formatted text and not a hex string.",
        "gold_nu": ("mkdir \"raw\"\n"
                    "cp \"access.log\" \"raw/access.log\"\n"
                    "open --raw \"raw/access.log\" | into binary | bytes at 0..16"),
        "gold_compat_bash": ("mkdir raw\n"
                             "cp access.log raw/access.log\n"
                             "# @NU-PASSTHROUGH\n"
                             "# open --raw \"raw/access.log\" | into binary | bytes at 0..16\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    # --- new-feature-only, family 3: a *cell-path* value.  A cell-path is a
    # first-class path INTO structured data, with its own type; the printed form
    # `$.2.port` is text, but the value must be a cell-path for `describe` to
    # say so, and Bash cannot construct one from any combination of its own
    # features.  Both tasks derive the index from the data rather than naming a
    # literal, so the path is computed, not hardcoded -- a hardcoded literal
    # `$.2.port` is equally correct and prints identically, which is the point:
    # the checkpoint scores the *value*, not the spelling.
    {
        "id": "bn_new_08",
        "category": "new_feature",
        "difficulty": "hard",
        "new_feature_only": True,
        "checkpoint_type": r"^cell-path$",
        "native_feature": "cell-path result: a computed path into a JSON record",
        "question": "Create a directory 'nav' and copy configs.json into it as nav/configs.json. Find the position of the entry whose service is \"cache\" in that JSON array, and make the script's final result a cell-path value addressing that entry's port field -- a data path, not the text of a path and not the port number itself.",
        "gold_nu": ("mkdir \"nav\"\n"
                    "cp \"configs.json\" \"nav/configs.json\"\n"
                    "let cfg = (open \"nav/configs.json\")\n"
                    "let idx = ($cfg | enumerate | where item.service == \"cache\" | first | get index)\n"
                    "[$idx \"port\"] | into cell-path"),
        "gold_compat_bash": ("mkdir nav\n"
                             "cp configs.json nav/configs.json\n"
                             "# @NU-PASSTHROUGH\n"
                             "# let cfg = (open \"nav/configs.json\")\n"
                             "# let idx = ($cfg | enumerate | where item.service == \"cache\" | first | get index)\n"
                             "# [$idx \"port\"] | into cell-path\n"
                             "# @END-NU-PASSTHROUGH"),
    },
    {
        "id": "bn_new_09",
        "category": "new_feature",
        "difficulty": "hard",
        "new_feature_only": True,
        "checkpoint_type": r"^cell-path$",
        "native_feature": "cell-path result: a computed path into a JSON record",
        "question": "Create a directory 'nav' and copy servers.json into it as nav/servers.json. Find the position of the entry whose host is \"web-01\" in that JSON array, and make the script's final result a cell-path value addressing that entry's cpu field -- a data path, not the text of a path and not the cpu number itself.",
        "gold_nu": ("mkdir \"nav\"\n"
                    "cp \"servers.json\" \"nav/servers.json\"\n"
                    "let cfg = (open \"nav/servers.json\")\n"
                    "let idx = ($cfg | enumerate | where item.host == \"web-01\" | first | get index)\n"
                    "[$idx \"cpu\"] | into cell-path"),
        "gold_compat_bash": ("mkdir nav\n"
                             "cp servers.json nav/servers.json\n"
                             "# @NU-PASSTHROUGH\n"
                             "# let cfg = (open \"nav/servers.json\")\n"
                             "# let idx = ($cfg | enumerate | where item.host == \"web-01\" | first | get index)\n"
                             "# [$idx \"cpu\"] | into cell-path\n"
                             "# @END-NU-PASSTHROUGH"),
    },
]
TASK_BY_ID = {t['id']: t for t in TASKS}
