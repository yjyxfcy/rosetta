### Current script (partial.nu)

print (open --raw "orders.tsv" | lines | skip 1 | str join (char nl) | from tsv -n | group-by column6 | items {|k,v| let s = ($v | get column5 | into float | math sum); {key: $k, sum: $s}} | sort-by {|r| ($r.sum | into float)} -r | each {|r| $"($r.sum) ($r.key)"} | str join "\n")
open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length), revenue: ($v | get amount | into float | math sum)}}


### Change request

每个类别除了订单数和金额合计，再加一列 avg 表示该类别订单金额的平均值，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
