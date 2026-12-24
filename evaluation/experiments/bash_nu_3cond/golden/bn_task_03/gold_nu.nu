mkdir "logs"
cp "project/logs/error.log" "logs/copy.log"
mv "logs/copy.log" "logs/renamed.log"
ls logs/**/* | where type == file | each {|f| {name: $f.name, sz: ($f.size | into int)}} | each {|r| $"($r.name)"} | str join "\n"