### Current script (partial.nu)

mkdir "out"
cp "orders.tsv" "out/orders.txt"
print (open --raw "out/orders.txt" | lines | length)
open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length)}}


### Change request

统计改成按订单状态（status）分组，输出的列名也跟着改成 status，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
