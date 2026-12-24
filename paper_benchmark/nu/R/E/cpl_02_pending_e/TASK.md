### Current script (partial.nu)

let n = (open --raw "orders.tsv" | lines | str join (char nl) | from tsv -n | where {|r| (($r | values | str join " ") =~ "pending") } | length)
print $"Pending: ($n)"
open --raw "orders.tsv" | from tsv | group-by status | items {|k,v| {status: $k, total: ($v | get amount | into float | math sum)}}


### Change request

把每个状态的总金额改成平均金额，输出的列名也从 total 改成 avg，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
