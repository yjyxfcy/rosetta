print (open --raw "access.log" | lines | where {|l| ($l =~ "GET") } | length)
mkdir "raw"
cp "access.log" "raw/access.log"
open --raw "raw/access.log" | into binary
