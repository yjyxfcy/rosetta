mkdir nav
cp servers.json nav/servers.json
# @NU-PASSTHROUGH
# let cfg = (open "nav/servers.json")
# let idx = ($cfg | enumerate | where item.host == "web-01" | first | get index)
# [$idx "cpu"] | into cell-path
# @END-NU-PASSTHROUGH