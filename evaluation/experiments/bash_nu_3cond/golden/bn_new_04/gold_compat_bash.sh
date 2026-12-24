mkdir summary
cp orders.tsv summary/orders.txt
# @NU-PASSTHROUGH
# let rows = (open --raw "orders.tsv" | from tsv)
# {orders: ($rows | length), customers: ($rows | get customer_id | uniq | length), categories: ($rows | get category | uniq | length)}
# @END-NU-PASSTHROUGH