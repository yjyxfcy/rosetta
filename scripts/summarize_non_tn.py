"""Recompute descriptive non-TN results from archived counts, without model calls."""
import csv, statistics
from pathlib import Path
from collections import defaultdict
root=Path(__file__).resolve().parents[1]
cells=defaultdict(dict)
with (root/'replication_data/non_tn_counts.csv').open() as f:
    for r in csv.DictReader(f):
        n,passed,valid=map(int,(r['n'],r['pass'],r['compile']))
        key=r['pair'],r['model']
        assert key not in cells[r['condition']]
        assert 0<=passed<=valid<=n and n-valid==int(r['compile_fail'])
        cells[r['condition']][key]=(passed,n)
assert len(cells)==6
for condition,group in cells.items():
    assert len(group)==12
    print(condition, 'macro %.1f%%' % statistics.mean(100*x/n for x,n in group.values()),
          'pooled %d/%d' % tuple(map(sum,zip(*group.values()))))
