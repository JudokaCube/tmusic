"""Lightweight access to the local player socket."""
import json
import os
from pathlib import Path
import socket

def runtime_dir():
    root = Path(os.environ.get('XDG_RUNTIME_DIR',f'/tmp/tmusic-{os.getuid()}'))/'tmusic'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if root.is_symlink() or root.stat().st_uid!=os.getuid():
        raise RuntimeError('Unsafe runtime directory')
    root.chmod(0o700)
    return root

def request(command, *, timeout=60, **args):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(timeout)
        try: client.connect(str(runtime_dir()/'control.sock'))
        except (FileNotFoundError,ConnectionRefusedError): raise RuntimeError('tmusic is not running') from None
        client.sendall((json.dumps(dict(command=command,**args))+'\n').encode())
        with client.makefile('r') as stream: result=json.loads(stream.readline(8_000_001))
    if 'error' in result: raise RuntimeError(result['error'])
    return result.get('result')

