"""Build non-TN workspaces, rejecting any task set other than the paper set."""
import json,os,sys,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
if root.parent.name!='.replay':sys.exit('Use a prepared .replay workspace only.')
catalog=json.loads((root.parents[1]/'paper_benchmark/catalog.json').read_text(encoding='utf8'))
for prefix,folder in [('PRQL','sql_prql_3cond'),('Bash','bash_nu_3cond'),('Verilog','eda_4cond')]:
    tasks=[r['id'] for r in catalog if r['group']=='R' and r['pair'].startswith(prefix)]
    d=root/'evaluation/experiments'/folder
    if (d/'manifest.json').exists() or (d/'runs').exists():sys.exit('Refusing to overwrite '+folder)
    flags={"Bash":"bash_native nu_native nu_guide nu_retry nu_skill nu_compat","Verilog":"bare_verilog bare_sv sv_guide sv_retry sv_skill compat_sv"}
    extra=["--conds",*flags[prefix].split()] if prefix in flags else []
    subprocess.run([sys.executable,str(d/'setup.py'),'--tasks',*tasks,*extra],cwd=root,env=dict(os.environ,PYTHONPATH=str(root/'src'),PYTHONUTF8='1'),check=True)
    rows=json.loads((d/'manifest.json').read_text(encoding='utf8'))
    assert set(x['task'] for x in rows)==set(tasks)
    assert len(rows)==len(set((x['task'],x['condition'],int(x['rep'])) for x in rows))==18*len(tasks)
    print(folder,len(rows),'verified',flush=True)
