#!/usr/bin/env python3
"""Install verified Chinese ASR assets in this Runner only; never opens a microphone."""
import argparse
import hashlib
import json
from pathlib import Path,PurePosixPath
import re
import subprocess
import tarfile
import tempfile

base=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--serial',required=True)
parser.add_argument('--model-audit',type=Path,required=True,help='Audit JSON beside the extracted model directory')
parser.add_argument('--fixture',type=Path,help='Synthetic PCM fixture beside its manifest.json')
args=parser.parse_args()
adb=['adb','-s',args.serial];package='dev.contextagent.runner'
def run(cmd,**kwargs):
    kwargs.setdefault('timeout',30)
    return subprocess.run(cmd,capture_output=True,check=True,**kwargs).stdout
def shell(*cmd):return run([*adb,'shell','-T','run-as',package,*cmd]).decode().strip()
def exists(path):
    p=subprocess.run([*adb,'shell','-T','run-as',package,'test','-e',path],capture_output=True,timeout=15)
    assert p.returncode in (0,1),p.stderr.decode();return p.returncode==0
version=run([*adb,'shell','dumpsys','package',package]).decode()
match=re.search(r'versionCode=(\d+)',version);assert match and int(match[1])>=15,'Install the ASR-enabled Runner candidate first'
audit=json.loads(args.model_audit.read_text())
model=args.model_audit.resolve().parent/audit['model'];files=audit['files_sha256']
for name,digest in files.items():
    path=PurePosixPath(name);assert not path.is_absolute() and '..' not in path.parts
    assert re.fullmatch(r'[A-Za-z0-9_./-]+',name)
    assert hashlib.sha256((model/name).read_bytes()).hexdigest()==digest
if args.fixture:
    fixture=args.fixture.resolve()
    fm=json.loads((fixture.parent/'manifest.json').read_text())
    assert fm['status']=='valid_synthetic_fixture' and fm['speech_frames']>=16000 and fm['speech_rms_int16']>100
    assert hashlib.sha256(fixture.read_bytes()).hexdigest()==fm['pcm_sha256']
def verify(remote,inventory):
    for name,digest in inventory.items():assert shell('sha256sum',remote+'/'+name).split()[0]==digest,name
target='files/models/asr-cn';partial=target+'.partial-v1'
shell('mkdir','-p','files/models')
if exists(target):verify(target,files)
else:
    assert not exists(partial),'Inspect the prior partial model; never overwrite it'
    shell('mkdir',partial)
    with tempfile.TemporaryFile() as archive:
        with tarfile.open(fileobj=archive,mode='w') as tar:
            for name in sorted(files):tar.add(model/name,arcname=name,recursive=False)
        archive.seek(0)
        subprocess.run([*adb,'shell','-T','run-as',package,'tar','-xf','-','-C',partial],stdin=archive,check=True,timeout=180)
    verify(partial,files);shell('mv',partial,target)
if args.fixture:
    remote_fixture='files/contextagent/test-fixtures/asr-cn.pcm'
    shell('mkdir','-p','files/contextagent/test-fixtures')
    if exists(remote_fixture):assert shell('sha256sum',remote_fixture).split()[0]==fm['pcm_sha256']
    else:
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive,mode='w') as tar:tar.add(fixture,arcname='asr-cn.pcm',recursive=False)
            archive.seek(0)
            subprocess.run([*adb,'shell','-T','run-as',package,'tar','-xf','-','-C','files/contextagent/test-fixtures'],stdin=archive,check=True,timeout=30)
        assert shell('sha256sum',remote_fixture).split()[0]==fm['pcm_sha256']
report=dict(status='assets_installed',serial=args.serial,package=package,version_code=int(match[1]),
            model=audit['model'],model_archive_sha256=audit['archive_sha256'],files_verified=len(files),fixture_sha256=fm['pcm_sha256'] if args.fixture else None,
            microphone_opened=False,recognition_run=False,permissions_changed=False)
out=base/'artifacts/phone-run/asr-install';out.mkdir(parents=True,exist_ok=True)
(out/'asset-install.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
