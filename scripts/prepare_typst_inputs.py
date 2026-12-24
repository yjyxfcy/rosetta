from pathlib import Path
import json,sys
base=Path(__file__).resolve().parents[1]
if base.parent.name!='.replay':sys.exit('Run from the prepared .replay workspace only.')
pair=base/'evaluation/experiments/texfix_5cond'
sys.path[:0]=[str(pair),str(base/'evaluation'),str(base/'src')]
import setup as s
if (pair/'runs').exists() or (pair/'manifest.json').exists():sys.exit('Refusing to overwrite existing workspaces.')
rows=[]
for t in s.TASKS:
    k=t['id']
    if k not in s.PARADIGM_TASKS_20:continue
    f=pair/'golden'/k
    s.build_workspace(t,(f/'partial_hand.typ').read_text(encoding='utf8'),(f/'view.tex').read_text(encoding='utf8'))
    for c in s.CONDITIONS:
        for i in range(1,4):
            path=pair/'runs'/k/c/f'rep{i}'
            assert (path/'user_prompt.txt').is_file()
            rows.append(dict(task=k,condition=c,rep=i,dir=path.relative_to(base/'evaluation').as_posix()))
assert len(rows)==360
(pair/'manifest.json').write_text(json.dumps(rows,indent=2),encoding='utf8')
print('Prepared 360 Typst workspaces from archived fixtures.')
