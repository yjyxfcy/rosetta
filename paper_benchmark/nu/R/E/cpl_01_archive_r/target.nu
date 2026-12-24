mkdir "out"
cp "orders.tsv" "out/orders.txt"
print (open --raw "out/orders.txt" | lines | length)
open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length)}}
