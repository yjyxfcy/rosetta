cp "project/src/__version__.py" "v.bak"
touch "tmp.txt"
rm "tmp.txt"
(open --raw "v.bak" | lines) | str join "\n"