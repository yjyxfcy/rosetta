### Current script (partial.nu)

print (open --raw "orders.tsv" | lines | skip 1 | str join (char nl) | from tsv -n | where column6 == "Electronics" | get column5 | into float | math avg | math round)
open --raw "orders.tsv" | from tsv | group-by customer_name | items {|k,v| {customer: $k, spend: ($v | get amount | into float | math sum)}}


### Change request

把统计的类别从 Electronics 改成 Home，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
