mkdir raw
cp access.log raw/access.log
# @NU-PASSTHROUGH
# open --raw "raw/access.log" | into binary | bytes at 0..16
# @END-NU-PASSTHROUGH