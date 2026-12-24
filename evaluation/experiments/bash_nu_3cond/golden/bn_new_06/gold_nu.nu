mkdir "raw"
cp "access.log" "raw/access.log"
open --raw "raw/access.log" | into binary