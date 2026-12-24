cp "orders.tsv" "orders_backup.tsv"
open --raw "orders.tsv" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}