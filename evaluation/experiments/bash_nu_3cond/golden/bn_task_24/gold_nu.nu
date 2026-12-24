["alpha.txt" "beta.txt" "gamma.txt"] | each {|f|
  print $"process ($f)"
}
| ignore