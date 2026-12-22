"""Verify actual terminal detach/reattach keeps the same player and position."""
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

with tempfile.TemporaryDirectory(prefix='tmusic-background-') as tmp:
    root=Path(tmp);(root/'runtime').mkdir(mode=0o700)
    env=dict(os.environ,TERM='xterm-256color',XDG_RUNTIME_DIR=str(root/'runtime'),XDG_CONFIG_HOME=str(root/'config'),XDG_STATE_HOME=str(root/'state'),XDG_CACHE_HOME=str(root/'cache'))
    env['PULSE_SERVER']=os.environ.get('PULSE_SERVER','unix:'+os.environ.get('XDG_RUNTIME_DIR',f'/run/user/{os.getuid()}')+'/pulse/native')
    cfg=root/'config/tmusic/settings.json';cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({'check_updates':False,'mpris':False,'volume':0,'lyrics':False,'restore_queue':False}))
    song=root/'silence.wav'
    with wave.open(str(song),'wb') as audio:
        audio.setparams((1,2,44100,0,'NONE','not compressed'));audio.writeframes(b'\0\0'*44100*60)
    def command(*args):
        result=subprocess.run([sys.executable,'-m','tmusic',*args],env=env,capture_output=True,text=True,timeout=10)
        assert result.returncode==0,result.stderr
        return json.loads(result.stdout) if result.stdout.startswith('{') else result.stdout
    def terminal():
        master,slave=pty.openpty();fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',32,110,0,0))
        process=subprocess.Popen([sys.executable,'-m','tmusic'],stdin=slave,stdout=slave,stderr=slave,env=env)
        os.close(slave);return process,master
    def drain(fd,seconds=1):
        output=b'';end=time.monotonic()+seconds
        while time.monotonic()<end:
            if select.select([fd],[],[],.02)[0]:
                try: output+=os.read(fd,65536)
                except OSError: break
        return output
    processes=[];fds=[]
    try:
        process,fd=terminal();processes.append(process);fds.append(fd)
        assert b'LIBRARY' in drain(fd,2)
        command('play',str(song))
        for _ in range(50):
            first=command('status')
            if first['status']=='Playing': break
            time.sleep(.1)
        assert first['status']=='Playing',first
        os.write(fd,b'q');drain(fd);process.wait(timeout=5)
        # Detach may close the PTY before mpv publishes its next position update.
        for _ in range(30):
            second=command('status')
            if second['status']!='Playing' or second['position']>first['position']: break
            time.sleep(.1)
        assert second['status']=='Playing' and second['position']>first['position'],(first,second)
        process,fd=terminal();processes.append(process);fds.append(fd)
        output=drain(fd,1)
        assert b'LIBRARY' in output,output[-1000:]
        assert b'\x1b[2J' in output,'Reattached terminal was not fully cleared'
        third=command('status');assert third['position']>second['position']
        # Second attachment is rejected without disturbing playback.
        duplicate,other=terminal();processes.append(duplicate);fds.append(other)
        rejected=drain(other,1);duplicate.wait(timeout=5)
        assert b'already open' in rejected,rejected
        # Terminal closure while a modal is open must also detach.
        os.write(fd,b's');drain(fd,.3);process.terminate();process.wait(timeout=5);time.sleep(.4)
        assert command('status')['status']=='Playing'
        process,fd=terminal();processes.append(process);fds.append(fd)
        assert b'LIBRARY' in drain(fd,1)
        os.write(fd,b'Q');drain(fd);process.wait(timeout=5)
        for _ in range(50):
            if not (root/'runtime/tmusic/control.sock').exists():break
            time.sleep(.1)
        assert not (root/'runtime/tmusic/control.sock').exists()
        print('Background playback, reattachment, duplicate-window rejection, terminal closure and full quit passed')
    finally:
        subprocess.run([sys.executable,'-m','tmusic','quit'],env=env,capture_output=True,timeout=10)
        for process in processes:
            if process.poll() is None:process.terminate();process.wait(timeout=5)
        for fd in fds:os.close(fd)
