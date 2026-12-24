let n = (open --raw "orders.tsv" | lines | str join (char nl) | from tsv -n | where {|r| (($r | values | str join " ") =~ "pending") } | length)
print $"Pending: ($n)"