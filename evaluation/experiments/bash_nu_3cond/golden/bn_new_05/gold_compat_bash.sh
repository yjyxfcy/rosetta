mkdir out
cp orders.tsv out/orders.txt
# @NU-PASSTHROUGH
# open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length), revenue: ($v | get amount | into float | math sum)}}
# @END-NU-PASSTHROUGH