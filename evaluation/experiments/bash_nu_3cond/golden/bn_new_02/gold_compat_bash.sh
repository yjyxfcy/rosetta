cp orders.tsv orders_backup.tsv
# @NU-PASSTHROUGH
# open --raw "orders.tsv" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}
# @END-NU-PASSTHROUGH