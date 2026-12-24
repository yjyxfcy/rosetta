"""Prepare a separate workspace. Never overwrite existing answers."""
from pathlib import Path
import argparse,shutil,sys,subprocess,os
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--backend',choices=['frozen','current'],default='frozen')
parser.add_argument('--gates',action='store_true')
args=parser.parse_args()
db_dir = root / 'evaluation/experiments/sql_prql_3cond/benchmark/databases'
if len(list(db_dir.glob('*.db'))) < 9:
    sys.exit('Restore Spider first: python scripts/restore_spider.py ../spider.zip (see reproduction/README.md)')
work=root/'.replay'/args.backend
work.mkdir(parents=True,exist_ok=False)
src=root if args.backend=='current' else root/'reproduction/frozen'
for path in ['evaluation','scripts','replication_data','src/compat_layer']:
    shutil.copytree((src if path.startswith('src/') else root)/path,work/path,ignore=shutil.ignore_patterns('__pycache__','runs','.venv'))
env=dict(os.environ,PYTHONPATH=str(work/'src'),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
def run(*args):
    subprocess.run([sys.executable,*args],cwd=work,env=env,check=True)
run('-c',"from pathlib import Path;import compat_layer;assert Path(compat_layer.__file__).resolve().is_relative_to(Path('src').resolve())")
run('scripts/check_paper_tasksets.py')
# Isolate gold-backed outputs from the agent workspace.
if args.gates:
    import tempfile
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        smoke=Path(tmp)
        for sub in ('scripts','evaluation/experiments/texfix_threeway','evaluation/experiments/sql_prql_3cond','src/compat_layer'):
            shutil.copytree(work/sub,smoke/sub)
        subprocess.run([sys.executable,'scripts/smoke_sql_prql.py'],cwd=smoke,env=env,check=True)
    for folder,script,opt in [('texfix_5cond','cov_build.py','--gate-only'),('eda_4cond','cov_sv_build.py','--gate-only'),('bash_nu_3cond','_completion_suite.py','gate')]:
        run('evaluation/experiments/'+folder+'/'+script,opt)
print('Prepared',work.relative_to(root))

