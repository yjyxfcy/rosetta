mkdir logs
cp project/logs/error.log logs/copy.log
mv logs/copy.log logs/renamed.log
find logs -type f