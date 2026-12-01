"""Search, queue and play a silent local track without leaving Cinema."""
import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import wave
from pathlib import Path

CHILD='''import curses,json,sys
from pathlib import Path
from tmusic import config
from tmusic.runtime import Runtime
from tmusic.service import track
from tmusic.ui import UI
settings=dict(config.DEFAULTS,app_layout='cinema',offline=True,check_updates=False,dock_cinema='queue')
runtime=Runtime(settings)
item=track({'videoId':'local-test','title':'Cinema test song','artists':[{'name':'Test artist'}],'duration':'0:10'})
item['path']=sys.argv[1]
runtime.service.search=lambda query:[item]
def run(screen):
 ui=UI(screen,runtime.player,runtime.integrations)
 ui.workspace_focus='queue'
 original=ui.poll
 def poll():
  original()
  state=runtime.player.status()
  Path(sys.argv[2]).write_text(json.dumps({'layout':ui.settings['app_layout'],'queue':len(runtime.player.queue.items),'title':(state['track'] or {}).get('title'),'status':state['status']}))
 ui.poll=poll
 ui.run()
try:curses.wrapper(run)
finally:runtime.close()
'''

with tempfile.TemporaryDirectory(prefix='tmusic-cinema-') as folder:
    root=Path(folder);path=root/'silence.wav';state=root/'state.json'
    with wave.open(str(path),'wb') as audio:
        audio.setnchannels(2);audio.setsampwidth(2);audio.setframerate(48000)
        audio.writeframes(b'\0'*(48000*4*10))
    master,slave=pty.openpty()
    fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',32,110,0,0))
    env=dict(os.environ,TERM='xterm-256color',XDG_CONFIG_HOME=folder+'/config',XDG_STATE_HOME=folder+'/state',XDG_CACHE_HOME=folder+'/cache',XDG_RUNTIME_DIR=folder+'/runtime')
    env['PULSE_SERVER']=os.environ.get('PULSE_SERVER','unix:'+os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}')+'/pulse/native')
    Path(env['XDG_RUNTIME_DIR']).mkdir(mode=0o700)
    process=subprocess.Popen([sys.executable,'-c',CHILD,str(path),str(state)],stdin=slave,stdout=slave,stderr=slave,env=env)
    os.close(slave);output=bytearray()
    def drain(duration=.6):
        deadline=time.monotonic()+duration
        while time.monotonic()<deadline:
            if select.select([master],[],[],.02)[0]:
                try: output.extend(os.read(master,65536))
                except OSError: break
    def send(keys): os.write(master,keys);drain()
    try:
        drain(1)
        send(b'/test\r');send(b'\r');send(b'add\r');send(b'\x1b')
        data=json.loads(state.read_text())
        assert data['queue']==1 and data['layout']=='cinema',bytes(output[-2000:])
        send(b'/test\r');send(b'\r');send(b'\r')
        for _ in range(20):
            drain(.1)
            data=json.loads(state.read_text())
            if data['status']=='Playing': break
        assert data['title']=='Cinema test song' and data['status']=='Playing' and data['layout']=='cinema',data
        send(b'q');process.wait(timeout=6)
        assert process.returncode==0 and b'Traceback' not in output,bytes(output[-2000:])
        print('Cinema search, queue selection, playback and retained layout passed')
    finally:
        if process.poll() is None: process.terminate();process.wait(timeout=5)
        os.close(master)
