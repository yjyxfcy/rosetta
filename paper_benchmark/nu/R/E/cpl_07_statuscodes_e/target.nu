print (open --raw "access.log" | lines | each {|l| let p = ($l | split row ' '); {f0: ($p | get 0), f8: ($p | get 8)}} | where {|r| ($r.f8 | into float) >= 500} | sort-by {|r| $"($r.f0) ($r.f8)"} | uniq | each {|r| $"($r.f0) ($r.f8)"} | str join "\n")
mkdir "raw"
cp "access.log" "raw/access.log"
open --raw "raw/access.log" | into binary | bytes at 0..16
