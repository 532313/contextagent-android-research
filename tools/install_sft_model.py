#!/usr/bin/env python3
"""Import the verified text model into Runner, reusing the on-device bench copy."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import tempfile

base=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--serial',required=True)
p.add_argument('--model-dir',type=Path,required=True,help='External directory containing export-manifest.json and verified model assets')
a=p.parse_args()
folder=a.model_dir.resolve();manifest=json.loads((folder/'export-manifest.json').read_text())
assert manifest['status']=='completed' and manifest['base_repo']=='Qwen/Qwen2.5-7B-Instruct'
assert manifest['variant']=='canonical' and manifest['planner_protocol']=='canonical-sft-v1'
assert manifest['quantization']=='pure Q4_0'
adb=['adb','-s',a.serial];package='dev.contextagent.runner'
def shell(args,check=True,timeout=30):
    r=subprocess.run([*adb,'shell',shlex.join(args)],capture_output=True,timeout=timeout)
    if check:assert r.returncode==0,r.stderr.decode(errors='replace')
    return r
def app(args,**kw):return shell(['run-as',package,*args],**kw)
info=shell(['dumpsys','package',package]).stdout.decode();m=re.search(r'versionCode=(\d+)',info)
assert m and int(m[1])>=16,'Install the EOS-guarded Runner0.16 first'
weight='model-Q4_0.gguf';public='/data/local/tmp/contextagent/models/canonical-v2/'+weight
assert shell(['sha256sum',public],timeout=120).stdout.decode().split()[0]==manifest['files_sha256'][weight]
files={n:v for n,v in manifest['files_sha256'].items() if n!=weight}
files['export-manifest.json']=hashlib.sha256((folder/'export-manifest.json').read_bytes()).hexdigest()
for name,digest in files.items():
    assert Path(name).name==name
    assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest,name
target='files/models/text-sft';partial=target+'.partial-v2'
def verify(path):
    for name,digest in {**files,weight:manifest['files_sha256'][weight]}.items():
        assert app(['sha256sum',path+'/'+name],timeout=120).stdout.decode().split()[0]==digest,name
if app(['test','-e',target],check=False).returncode==0:verify(target)
else:
    assert app(['test','-e',partial],check=False).returncode!=0,'Inspect the existing partial import; never overwrite'
    app(['mkdir','-p',partial])
    # Same shell-to-run-as pipe used by the existing model importer; no Wi-Fi retransmission.
    command='set -o pipefail; '+shlex.join(['cat',public])+' | '+shlex.join(['run-as',package,'sh','-c','cat > '+shlex.quote(partial+'/'+weight)])
    subprocess.run([*adb,'shell',command],check=True,capture_output=True,timeout=300)
    with tempfile.TemporaryFile() as archive:
        with tarfile.open(fileobj=archive,mode='w') as tar:
            for name in sorted(files):tar.add(folder/name,arcname=name,recursive=False)
        archive.seek(0)
        subprocess.run([*adb,'shell','-T','run-as',package,'tar','-xf','-','-C',partial],stdin=archive,check=True,timeout=60)
    verify(partial);app(['mv',partial,target])
report=dict(status='verified_private_model_imported',serial=a.serial,package=package,version_code=int(m[1]),
            directory=target,model_sha256=manifest['files_sha256'][weight],asset_files=len(files),
            model_selected=False,default_model_changed=False,inference_executed=False)
out=base/'artifacts/phone-run/sft-install';out.mkdir(parents=True,exist_ok=True)
(out/'model-install.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
