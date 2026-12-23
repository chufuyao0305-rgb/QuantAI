"""Curated offline local releases. Never include configuration, databases or artifacts."""
import argparse,hashlib,json,os,platform,re,shutil,subprocess,sys
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timezone

PLATFORM=Path(__file__).resolve().parents[1]
COMMIT='1441337941cfca71085719daa1997cb3a4335694'
SKIP={'__pycache__','.pytest_cache'}
WINDOWS_QLIB_LOCK='requirements-qlib-win-py312.lock.txt'
LINUX_QLIB_LOCK='requirements-qlib-linux-py312.lock.txt'


def fingerprint(value): return sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def file_sha(path):
    h=sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()


def files(root,hashes=True):
    root=Path(root)
    if not root.is_dir() or root.is_symlink() or root.is_junction(): raise ValueError('RELEASE_LINKED_OR_MISSING_PATH')
    result={}
    for p in sorted(Path(root).rglob('*')):
        if any(v in SKIP for v in p.relative_to(root).parts): continue
        if p.is_symlink() or p.is_junction(): raise ValueError('RELEASE_LINKED_PATH')
        if p.is_file(): result[p.relative_to(root).as_posix()]=dict(size=p.stat().st_size,sha256=file_sha(p) if hashes else None)
    return result


def copy_tree(source,destination):
    files(source,hashes=False) # reject links before shutil can follow them
    shutil.copytree(source,destination,ignore=shutil.ignore_patterns(*SKIP))


def head(backend):
    # Avoid importing application configuration or touching a database.
    revisions={};parents=set()
    for p in (Path(backend)/'migrations/versions').glob('*.py'):
        code=p.read_text(encoding='utf-8-sig')
        r=re.search(r"^revision\s*(?::[^=]+)?=\s*['\"]([^'\"]+)",code,re.M)
        d=re.search(r"^down_revision\s*=\s*['\"]([^'\"]+)",code,re.M)
        if r: revisions[r.group(1)]=p.name
        if d: parents.add(d.group(1))
    tips=set(revisions)-parents
    if len(tips)!=1: raise ValueError('RELEASE_MIGRATION_GRAPH')
    return tips.pop()


def verify(root):
    root=Path(root).absolute();p=root/'release.json'
    if root.is_symlink() or root.is_junction() or not p.is_file() or p.is_symlink(): raise ValueError('RELEASE_MISSING')
    data=json.loads(p.read_text(encoding='utf-8'))
    identity={k:v for k,v in data.items() if k!='release_id'}
    if data.get('schema_version')!=1 or fingerprint(identity)!=data.get('release_id'): raise ValueError('RELEASE_MANIFEST_INVALID')
    for name,expected in data['files'].items():
        relative=Path(name)
        if relative.is_absolute() or '..' in relative.parts or ':' in name or '\\' in name: raise ValueError('RELEASE_MANIFEST_INVALID')
        target=root/relative
        # Folder inventories below reject links and compare hashes in one pass.
        if not any(name.startswith(folder+'/') for folder in data['immutable_roots']):
            if not target.is_file() or any(p.is_symlink() or p.is_junction() for p in (target,*target.parents) if root in p.parents): raise ValueError('RELEASE_FILES_CHANGED')
            if dict(size=target.stat().st_size,sha256=file_sha(target))!=expected: raise ValueError('RELEASE_FILES_CHANGED')
    for folder in data['immutable_roots']:
        relative=Path(folder)
        if relative.is_absolute() or '..' in relative.parts or ':' in folder or '\\' in folder: raise ValueError('RELEASE_MANIFEST_INVALID')
        actual={folder+'/'+k:v for k,v in files(root/relative).items()}
        expected={k:v for k,v in data['files'].items() if k.startswith(folder+'/')}
        if actual!=expected: raise ValueError('RELEASE_FILES_CHANGED')
    if head(root/'platform/backend')!=data['migration_head']: raise ValueError('RELEASE_MIGRATION_GRAPH')
    return data


def create(destination,api_wheels,qlib_wheels,source=PLATFORM):
    source=Path(source).resolve();destination=Path(destination).absolute()
    if destination.exists(): raise ValueError('RELEASE_DESTINATION_EXISTS')
    if not (source/'frontend/dist/index.html').is_file(): raise ValueError('RELEASE_BUILD_REQUIRED')
    from engines.tradingagents_paths import resolve_engine_dir
    engine=resolve_engine_dir(source)
    ref=source.parent/'references/TradingAgents'
    tree=subprocess.check_output(['git','-C',str(ref),'ls-tree','-r',COMMIT,'src'],text=True).strip().splitlines()
    for entry in tree:
        metadata,name=entry.split('\t');content=(engine/name).read_bytes().replace(b'\r\n',b'\n')
        if hashlib.sha1(b'blob '+str(len(content)).encode()+b'\0'+content).hexdigest()!=metadata.split()[2]: raise ValueError('RELEASE_ENGINE_SOURCE_CHANGED')
    repro_path=engine.parent/'build-reproduction.json'
    if not repro_path.is_file(): repro_path=source/'.tmp/m0-tradingagents/build-reproduction.json'
    reproduced=json.loads(repro_path.read_text())
    dist={k:v['sha256'] for k,v in files(engine/'dist').items()}
    if reproduced['commit']!=COMMIT or reproduced['status']!='passed' or reproduced['files']!=dist: raise ValueError('RELEASE_ENGINE_BUILD_UNVERIFIED')
    destination.mkdir(parents=True);app=destination/'platform';backend=app/'backend';backend.mkdir(parents=True)
    for p in (source/'backend').glob('*.py'):
        if not p.name.startswith(('test_','check_','dbg_')): shutil.copy2(p,backend/p.name)
    for name in ('requirements.lock','alembic.ini'): shutil.copy2(source/'backend'/name,backend/name)
    shutil.copy2(source/'backend/dev-https.ps1',backend/'dev-https.ps1')
    shutil.copy2(source/'run.ps1',app/'run.ps1')
    for name in ('migrations','engines'): copy_tree(source/'backend'/name,backend/name)
    copy_tree(source/'frontend/dist',app/'frontend/dist')
    for name in ('package.json','package-lock.json'): shutil.copy2(source/'frontend'/name,app/'frontend'/name)
    experiment=app/'experiments/m0';experiment.mkdir(parents=True)
    is_linux=platform.system()=='Linux'
    qlib_lock=LINUX_QLIB_LOCK if is_linux else WINDOWS_QLIB_LOCK
    for name in ('verify_qlib_pipeline.py','verify_qlib_model_backtest.py',qlib_lock): shutil.copy2(source/'experiments/m0'/name,experiment/name)
    reference=destination/'references/qlib';(reference/'scripts').mkdir(parents=True)
    for name in ('LICENSE','scripts/dump_bin.py'): shutil.copy2(source.parent/'references/qlib'/name,reference/name)
    locked=app/'vendor/tradingagents/locked-14413379';locked.mkdir(parents=True)
    for name in ('src','dist','node_modules','licenses'):
        if (engine/name).exists(): copy_tree(engine/name,locked/name)
    for name in ('package.json','package-lock.json','LICENSE'): shutil.copy2(engine/name,locked/name)
    (locked/'pinned-source-tree.json').write_text(json.dumps(dict(commit=COMMIT,tree=tree),sort_keys=True),encoding='utf-8')
    for wheels,name in ((api_wheels,'api'),(qlib_wheels,'qlib')):
        target=destination/'wheelhouse'/name;target.mkdir(parents=True)
        candidates=list(Path(wheels).glob('*.whl'))
        if not candidates: raise ValueError('RELEASE_WHEELHOUSE_EMPTY')
        for p in candidates:
            if p.is_symlink() or p.is_junction(): raise ValueError('RELEASE_LINKED_PATH')
            shutil.copy2(p,target/p.name)
    immutable=['platform/backend','platform/frontend','platform/experiments','platform/vendor/tradingagents','references','wheelhouse']
    if is_linux:
        copy_tree(source/'deploy/linux',app/'deploy/linux')
        immutable.append('platform/deploy/linux')
    inventory={}
    for folder in immutable: inventory.update({folder+'/'+k:v for k,v in files(destination/folder).items()})
    inventory['platform/run.ps1']=dict(size=(app/'run.ps1').stat().st_size,sha256=file_sha(app/'run.ps1'))
    data=dict(schema_version=1,created_at=datetime.now(timezone.utc).isoformat(),python=sys.version.split()[0],system=platform.system(),machine=platform.machine(),
              node=subprocess.check_output(['node','--version'],text=True).strip(),migration_head=head(backend),immutable_roots=immutable,files=inventory,
              engine_commit=COMMIT,qlib_reference_commit=subprocess.check_output(['git','-C',str(source.parent/'references/qlib'),'rev-parse','HEAD'],text=True).strip(),
              scope='local_windows_synthetic',installation='fresh venvs from offline wheels; prebuilt frontend and pinned Node runtime artifact')
    data['release_id']=fingerprint(data)
    (destination/'release.json').write_text(json.dumps(data,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    verify(destination)
    return data


def install(root,python=sys.executable):
    root=Path(root).resolve();manifest=verify(root)
    version=subprocess.check_output([python,'-c','import sys;print(sys.version.split()[0])'],text=True).strip()
    if version!=manifest['python'] or platform.system()!=manifest['system'] or platform.machine()!=manifest['machine']: raise ValueError('RELEASE_PLATFORM_MISMATCH')
    is_linux=manifest['system']=='Linux'
    qlib_lock=LINUX_QLIB_LOCK if is_linux else WINDOWS_QLIB_LOCK
    targets=[(root/'platform/.tmp/m1',root/'platform/backend/requirements.lock',root/'wheelhouse/api'),
             (root/'platform/.venv-m0-qlib',root/'platform/experiments/m0'/qlib_lock,root/'wheelhouse/qlib')]
    if any(folder.exists() for folder,_,_ in targets): raise ValueError('RELEASE_ENVIRONMENT_EXISTS')
    for folder,requirements,wheels in targets:
        subprocess.run([python,'-m','venv',str(folder)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        executable=folder/('bin/python' if is_linux else 'Scripts/python.exe')
        result=subprocess.run([str(executable),'-m','pip','install','--no-index','--find-links',str(wheels),'-r',str(requirements),'--disable-pip-version-check'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if result.returncode: raise ValueError('RELEASE_OFFLINE_INSTALL_FAILED')
        if subprocess.run([str(executable),'-m','pip','check'],stdout=subprocess.PIPE,stderr=subprocess.PIPE).returncode: raise ValueError('RELEASE_DEPENDENCY_CONFLICT')
    report=dict(release_id=manifest['release_id'],python=version,status='installed',fresh_environments=True,network=False)
    (root/'installation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('create');p.add_argument('destination');p.add_argument('--api-wheels',required=True);p.add_argument('--qlib-wheels',required=True)
    for name in ('verify','install'): sub.add_parser(name).add_argument('directory')
    a=parser.parse_args()
    try:
        if a.command=='create': result=create(a.destination,a.api_wheels,a.qlib_wheels)
        elif a.command=='verify': result=verify(a.directory)
        else: result=install(a.directory)
        print(json.dumps({k:v for k,v in result.items() if k not in ('files','immutable_roots')},sort_keys=True))
    except Exception: print('{"error":"RELEASE_OPERATION_FAILED"}');raise SystemExit(1) from None


if __name__=='__main__': main()
