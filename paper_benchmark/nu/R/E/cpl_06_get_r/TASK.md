### Current script (partial.nu)

print (open --raw "access.log" | lines | where {|l| ($l =~ "GET") } | length)
mkdir "raw"
cp "access.log" "raw/access.log"
open --raw "raw/access.log" | into binary


### Change request

统计的关键词从 GET 改成 POST，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
