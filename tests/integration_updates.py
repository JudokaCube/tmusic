"""Install the official GitHub build in a disposable virtualenv."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from tmusic import config, updates

with tempfile.TemporaryDirectory(prefix='tmusic-update-test-') as folder:
    root=Path(folder)
    config.CACHE=root/'cache'
    info=updates.check(force=True)
    target=root/'venv'
    subprocess.run([sys.executable,'-m','venv','--system-site-packages',str(target)],check=True)
    script='''import json,sys
sys.path.insert(0,sys.argv[1])
from tmusic import updates
updates.__version__='0.0.0'
print(updates.install(json.loads(sys.argv[2])))
'''
    subprocess.run([str(target/'bin/python'),'-c',script,str(Path(__file__).resolve().parents[1]),json.dumps(info)],cwd=root,check=True,timeout=330)
    result=subprocess.check_output([str(target/'bin/python'),'-m','tmusic','--version'],cwd=root,text=True)
    assert result.strip()=='tmusic '+info['version'],result
    print('GitHub check, pinned-commit install, and installed CLI version passed')
