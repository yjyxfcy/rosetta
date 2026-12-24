### Current script (partial.nu)

print (open --raw "access.log" | lines | where {|l| ($l =~ "GET") } | length)
mkdir "raw"
cp "access.log" "raw/access.log"
open --raw "raw/access.log" | into binary


### Change request

最终结果改成 raw/access.log 前 8 个字节的字节缓冲区，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
