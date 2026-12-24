let n = (open --raw "orders.tsv" | lines | str join (char nl) | from tsv -n | where {|r| (($r | values | str join " ") =~ "pending") } | length)
print $"Pending: ($n)"
open --raw "orders.tsv" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}
