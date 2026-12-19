"""Native release assembly. Run on the target OS with Python 3.11+."""
from pathlib import Path
import hashlib,json,os,platform,shutil,subprocess,sys,urllib.request

root=Path(__file__).resolve().parent
os.chdir(root)
osname={"Windows":"win32","Darwin":"darwin","Linux":"linux"}[platform.system()]
arch={"AMD64":"x64","x86_64":"x64","arm64":"arm64","aarch64":"arm64"}[platform.machine()]
version=json.loads(Path('package.json').read_text())['devDependencies']['electron']
art=f'electron-v{version}-{osname}-{arch}.zip'
url='https://github.com/electron/electron/releases/download/v'+version+'/'
def check(path,digest):
    with open(path,'rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest().lower()!=digest.lower():
            raise ValueError(path)
checks=urllib.request.urlopen(url+'SHASUMS256.txt',timeout=60).read().decode().splitlines()
digest=next(x.split()[0] for x in checks if x.split()[-1].lstrip('*')==art)
urllib.request.urlretrieve(url+art,art)
check(art,digest)
check('office-runtime.tar.gz','A1DB6798E695B8FBCDD85BFD8D0ADE6AF1A16919B957AC2BF458E4333D632484')
def run(*args,**kw):return subprocess.run(list(args),check=True,**kw)
run('tar','-xzf','office-runtime.tar.gz')
name='RingAvity-'+osname+'-'+arch
target=Path(name)
target.mkdir()
if osname=='win32':
    shutil.unpack_archive(art,target)
else:run('unzip','-q',art,'-d',str(target))
if osname=='darwin':
    bundle=target/'RingAvity.app'
    (target/'Electron.app').rename(bundle)
    content=bundle/'Contents'
    resources=content/'Resources'
    exe=content/'MacOS/Electron'
    for key,value in [('CFBundleDisplayName','RingAvity'),('CFBundleName','RingAvity'),('CFBundleIdentifier','org.ringavity.harness')]:
        run('plutil','-replace',key,'-string',value,str(content/'Info.plist'))
else:
    resources=target/'resources'
    suffix='.exe' if osname=='win32' else ''
    exe=target/('RingAvity'+suffix)
    (target/('electron'+suffix)).rename(exe)
(resources/'default_app.asar').unlink(missing_ok=True)
app=resources/'app'
app.mkdir()
for f in ['package.json','main.cjs','preload.cjs','office.cjs','store.cjs','tools.cjs']:
    shutil.copy2(f,app/f)
shutil.copytree('office-runtime',app/'office-runtime')
shutil.copytree('../harness/dist',app/'web')
if osname=='darwin':
    run('codesign','--force','--deep','--sign','-',str(bundle))
    run('codesign','--verify','--deep','--strict',str(bundle))
prefix=['xvfb-run','-a'] if osname=='linux' else []
flags=['--no-sandbox'] if osname=='linux' else []
run(*prefix,str(exe.resolve()),'--studio-test','--verify-release',*flags,timeout=70)
out=root/'artifacts'
out.mkdir(exist_ok=True)
if osname=='win32':
    shutil.make_archive(str(out/name),'zip',root,name)
elif osname=='darwin':
    run('ditto','-c','-k','--sequesterRsrc','--keepParent',name,str(out/(name+'.zip')))
else:
    run('tar','-czf',str(out/(name+'.tar.gz')),name)
for path in out.iterdir():
    with path.open('rb') as f:print(path.name,path.stat().st_size,hashlib.file_digest(f,'sha256').hexdigest())
