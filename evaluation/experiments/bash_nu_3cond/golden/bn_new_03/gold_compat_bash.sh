mkdir reports
cp orders.tsv reports/orders.txt
# @NU-PASSTHROUGH
# open --raw "orders.tsv" | from tsv | group-by customer_name | items {|k,v| {customer: $k, spend: ($v | get amount | into float | math sum)}}
# @END-NU-PASSTHROUGH