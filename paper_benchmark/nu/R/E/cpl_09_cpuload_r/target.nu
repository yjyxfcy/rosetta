print (open "servers.json" | where {|r| $r.status == "ok" } | select host cpu | first 5 | each {|r| $"($r.host) ($r.cpu)"} | str join "\n")
mkdir "nav"
cp "servers.json" "nav/servers.json"
let cfg = (open "nav/servers.json")
let idx = ($cfg | enumerate | where item.host == "web-01" | first | get index)
[$idx "cpu"] | into cell-path
