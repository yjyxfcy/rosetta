print (open "configs.json" | where {|r| $r.instances >= 2 } | select service instances | each {|r| $"($r.service) ($r.instances)"} | str join "\n")
mkdir "nav"
cp "configs.json" "nav/configs.json"
let cfg = (open "nav/configs.json")
let idx = ($cfg | enumerate | where item.service == "cache" | first | get index)
[$idx "port"] | into cell-path
