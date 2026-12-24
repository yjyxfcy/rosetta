from pathlib import Path
import json,sys,collections
root=Path(__file__).resolve().parents[1]
catalog=json.loads((root/'paper_benchmark/catalog.json').read_text(encoding='utf8'))
assert len(set((r['pair'],r['id']) for r in catalog))==len(catalog)==149
for r in catalog:
    folder=(root/r['folder']).resolve()
    assert folder.is_relative_to((root/'paper_benchmark').resolve())
    assert (folder/'TASK.md').is_file()
    if r['target']:assert (folder/r['target']).is_file()
ids={x['id'] for x in catalog if x['group']=='R/E'}
for tag in ['ds','glm','qwen']:
    rows=json.loads((root/f'replication_data/tn_requiring/tn_runs_{tag}.json').read_text(encoding='utf8'))['rows']
    assert all(x['model_tag']==tag for x in rows)
    assert {x['task'] for x in rows}==ids
    assert len(set((x['task'],x['condition'],x['rep']) for x in rows))==len(rows)==795
    for tid in ids:
        g=[x for x in rows if x['task']==tid]
        assert len(g)==15 and {int(x['rep']) for x in g}=={1,2,3}
        assert len({x['condition'] for x in g})==5
print('Verified 149 input folders and 2385 unique TN records.')
