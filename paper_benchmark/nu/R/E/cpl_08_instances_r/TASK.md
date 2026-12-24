### Current script (partial.nu)

print (open "configs.json" | where {|r| $r.instances >= 2 } | select service instances | each {|r| $"($r.service) ($r.instances)"} | str join "\n")
mkdir "nav"
cp "configs.json" "nav/configs.json"
let cfg = (open "nav/configs.json")
let idx = ($cfg | enumerate | where item.service == "cache" | first | get index)
[$idx "port"] | into cell-path


### Change request

实例数门槛从至少 2 个改成至少 3 个，其余部分保持不动。

### Output

Write the completed script to `final.nu` in this directory.
