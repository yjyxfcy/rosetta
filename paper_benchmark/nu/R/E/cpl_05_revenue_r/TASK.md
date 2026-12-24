### Current script (partial.nu)

print (open --raw "orders.tsv" | lines | skip 1 | str join (char nl) | from tsv -n | group-by column6 | items {|k,v| let s = ($v | get column5 | into float | math sum); {key: $k, sum: $s}} | sort-by {|r| ($r.sum | into float)} -r | each {|r| $"($r.sum) ($r.key)"} | str join "\n")
open --raw "orders.tsv" | from tsv | group-by category | items {|k,v| {category: $k, orders: ($v | length), revenue: ($v | get amount | into float | math sum)}}


### Change request

脚本会打印一份每个类别的汇总，每行形如 `<金额> <类别>`（金额在前、类别在后）。把这里的金额合计改成该类别下的订单条数（输出变成 `<条数> <类别>`），其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
