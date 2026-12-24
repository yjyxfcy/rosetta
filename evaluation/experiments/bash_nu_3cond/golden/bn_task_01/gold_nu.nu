mkdir "out"
cp "orders.tsv" "out/orders.txt"
print (open --raw "out/orders.txt" | lines | length)