### Current script (partial.nu)

print (open "servers.json" | where {|r| $r.status == "ok" } | select host cpu | first 5 | each {|r| $"($r.host) ($r.cpu)"} | str join "\n")
mkdir "nav"
cp "servers.json" "nav/servers.json"
let cfg = (open "nav/servers.json")
let idx = ($cfg | enumerate | where item.host == "web-01" | first | get index)
[$idx "cpu"] | into cell-path


### Change request

改成找 host 为 db-02 的那一项，最终结果指向它的 disk 字段，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
