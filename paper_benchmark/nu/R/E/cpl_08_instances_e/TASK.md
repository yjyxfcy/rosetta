### Current script (partial.nu)

print (open "configs.json" | where {|r| $r.instances >= 2 } | select service instances | each {|r| $"($r.service) ($r.instances)"} | str join "\n")
mkdir "nav"
cp "configs.json" "nav/configs.json"
let cfg = (open "nav/configs.json")
let idx = ($cfg | enumerate | where item.service == "cache" | first | get index)
[$idx "port"] | into cell-path


### Change request

改成找 service 为 worker 的那一项，最终结果指向它的 instances 字段，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
