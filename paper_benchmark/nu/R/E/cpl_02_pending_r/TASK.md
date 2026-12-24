### Current script (partial.nu)

let n = (open --raw "orders.tsv" | lines | str join (char nl) | from tsv -n | where {|r| (($r | values | str join " ") =~ "pending") } | length)
print $"Pending: ($n)"
open --raw "orders.tsv" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}


### Change request

统计的订单状态从 pending 改成 delivered，打印出来的标签也一起改成 Delivered，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
