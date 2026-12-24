mkdir "nav"
cp "configs.json" "nav/configs.json"
let cfg = (open "nav/configs.json")
let idx = ($cfg | enumerate | where item.service == "cache" | first | get index)
[$idx "port"] | into cell-path