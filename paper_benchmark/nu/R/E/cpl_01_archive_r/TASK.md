### Current script (partial.nu)

mkdir "out"
cp "orders.tsv" "out/orders.txt"
print (open --raw "out/orders.txt" | lines | length)
open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length)}}


### Change request

把归档目录从 out 改成 archive（脚本里所有引用一起改），脚本其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
