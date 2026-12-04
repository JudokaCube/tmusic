"""Private local control socket and playback lifecycle."""
import fcntl
import json
import math
import os
from pathlib import Path
import socket
import socketserver
import threading
import time

from . import config, diagnostics
from .player import Player
from .service import Service
from .integrations import Integrations


def runtime_dir():
    root = Path(os.environ.get('XDG_RUNTIME_DIR',f'/tmp/tmusic-{os.getuid()}'))/'tmusic'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if root.is_symlink() or root.stat().st_uid!=os.getuid():
        raise RuntimeError('Unsafe runtime directory')
    root.chmod(0o700)
    return root

def request(command, **args):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(60)
        try: client.connect(str(runtime_dir()/'control.sock'))
        except (FileNotFoundError,ConnectionRefusedError): raise RuntimeError('tmusic is not running') from None
        client.sendall((json.dumps(dict(command=command,**args))+'\n').encode())
        with client.makefile('r') as stream: result=json.loads(stream.readline(8_000_001))
    if 'error' in result: raise RuntimeError(result['error'])
    return result.get('result')

def validate_queue(items):
    if not isinstance(items,list) or len(items)>10000: raise ValueError('Invalid queue file')
    for item in items:
        if not isinstance(item,dict): raise ValueError('Invalid queue entry')
        for key in ('id','title','artist','album','art','kind','browse_id'):
            if not isinstance(item.get(key),str) or len(item[key])>8192: raise ValueError('Invalid queue metadata')
        if not isinstance(item.get('raw'),dict): raise ValueError('Invalid queue metadata')
        if type(item.get('duration')) not in (float,int) or not math.isfinite(item['duration']) or item['duration']<0: raise ValueError('Invalid duration')
        if item.get('path') and not Path(item['path']).is_absolute(): raise ValueError('Local paths must be absolute')
    return items


class Runtime:
    def __init__(self,settings):
        self.settings=settings
        self.stop=threading.Event()
        self.lock_file=(runtime_dir()/'instance.lock').open('a')
        try: fcntl.flock(self.lock_file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock_file.close()
            raise RuntimeError('tmusic is already running. Use tmusic commands to control it.') from None
        self.service=Service(settings)
        from .downloads import Downloads
        self.downloads=Downloads(self.service)
        self.player=Player(settings,self.service)
        self.player.downloads=self.downloads
        self.player.desktop_action=self.desktop_action
        self.integrations=Integrations(self.player)
        from .desktop import Bar
        self.bar=Bar(self.player)
        runtime=self
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.connection.settimeout(60)
                try:
                    payload=self.rfile.readline(1_000_001)
                    if len(payload)>1_000_000: raise ValueError('Request too large')
                    command=json.loads(payload)
                    result={'result':runtime.handle(command)}
                except Exception as exc:
                    diagnostics.record('Control request failed',exc)
                    result={'error':str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Request failed; check your connection or account'}
                try: self.wfile.write((json.dumps(result)+'\n').encode())
                except OSError: pass
        class Server(socketserver.ThreadingUnixStreamServer):
            daemon_threads=True
        path=runtime_dir()/'control.sock'
        path.unlink(missing_ok=True)
        self.server=Server(str(path),Handler)
        path.chmod(0o600)
        self.server_thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.server_thread.start()
        self.ticker=threading.Thread(target=self.tick,daemon=True)
        self.ticker.start()
        self.session_thread=threading.Thread(target=self.maintain_session,daemon=True)
        self.session_thread.start()

    def maintain_session(self):
        while not self.stop.is_set():
            self.service.renew_session()
            if self.stop.wait(60): break

    def tick(self):
        previous=time.monotonic()
        while not self.stop.wait(.05):
            now=time.monotonic()
            try: self.player.tick(now-previous); self.bar.idle()
            except Exception as exc:
                diagnostics.record('Playback update failed',exc)
                self.player.message='Playback update failed. Try another track or restart tmusic.'
            previous=now

    def handle(self,data):
        command=data.get('command')
        p=self.player
        if command=='bar': return self.bar.snapshot()
        if command=='bar-action':
            action=data.get('action')
            if action not in ('left','right','middle','scroll_up','scroll_down'): raise ValueError('Unknown bar gesture')
            return self.desktop_action(self.settings['bar_'+action])
        if command=='status': return p.status()
        if command=='queue': return p.queue.items
        if command in ('play','add'):
            query=data.get('query','')
            if query:
                path=Path(query).expanduser()
                if path.is_file():
                    items=[x for x in self.service.local_files(path.parent) if x['path']==str(path.resolve())]
                else: items=self.service.search(query,'songs')
                if not items: raise ValueError('No matching tracks')
                if command=='play': p.play_items(items[:1])
                else:
                    with p.lock: p.queue.add(items[:1],next=data.get('next',False)); p.invalidate()
            else: p.pause(False)
        elif command=='pause':
            if not p.stopped: p.pause(True)
        elif command=='toggle': p.pause()
        elif command=='next': p.next()
        elif command=='previous': p.previous()
        elif command=='stop': p.stop()
        elif command=='seek': p.seek(float(data['value']),absolute=data.get('absolute',False))
        elif command=='volume': p.volume(float(data['value']))
        elif command=='quit': self.stop.set()
        elif command=='shuffle':
            with p.lock:
                self.settings['shuffle']=not self.settings['shuffle']
                p.invalidate()
        elif command=='repeat':
            value=data.get('value','off')
            if value not in ('off','all','one'): raise ValueError('Repeat: off, all or one')
            with p.lock:
                self.settings['repeat']=value
                p.invalidate()
        else: raise ValueError('Unknown command')
        return p.status()

    def desktop_action(self,action):
        if action in ('show','settings'):
            from .desktop import show
            show(self.settings,action=='settings')
        elif action in ('volume_up','volume_down'):
            self.player.volume(max(0,min(100,self.settings['volume']+(5 if action=='volume_up' else -5))))
        elif action=='restart': self.player.seek(0,absolute=True)
        elif action!='none': return self.handle({'command':action})
        return self.player.status()

    def close(self):
        self.stop.set()
        self.ticker.join(timeout=4)
        self.server.shutdown()
        self.server.server_close()
        self.integrations.close()
        self.downloads.close()
        self.bar.close()
        self.player.close()
        config.save(self.settings)
        (runtime_dir()/'control.sock').unlink(missing_ok=True)
        fcntl.flock(self.lock_file,fcntl.LOCK_UN)
        self.lock_file.close()
