print (open --raw "orders.tsv" | lines | skip 1 | str join (char nl) | from tsv -n | group-by column4 | items {|k,v| {key: $k, count: ($v | length)}} | sort-by {|r| ($r.count | into float)} -r | each {|r| $"($r.count) ($r.key)"} | str join "\n")
let rows = (open --raw "orders.tsv" | from tsv)
{orders: ($rows | length), customers: ($rows | get customer_id | uniq | length), categories: ($rows | get category | uniq | length)}
