"""Exercise real curses navigation, settings, resize and exit in a PTY."""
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
from pathlib import Path


with tempfile.TemporaryDirectory(prefix='tmusic-terminal-') as temp:
    master,slave=pty.openpty()
    fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',32,110,0,0))
    env=dict(os.environ,TERM='xterm-256color',XDG_CONFIG_HOME=temp+'/config',
             XDG_RUNTIME_DIR=temp+'/runtime',XDG_STATE_HOME=temp+'/state',XDG_CACHE_HOME=temp+'/cache')
    Path(temp+'/runtime').mkdir(mode=0o700)
    settings_file=Path(temp+'/config/tmusic/settings.json')
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text(json.dumps({'check_updates':False,'mpris':False}))
    process=subprocess.Popen([sys.executable,'-m','tmusic'],stdin=slave,stdout=slave,stderr=slave,env=env)
    os.close(slave)
    output=bytearray()
    def drain(duration=.5):
        until=time.monotonic()+duration
        while time.monotonic()<until:
            if select.select([master],[],[],.02)[0]:
                try: output.extend(os.read(master,65536))
                except OSError: break
    def send(keys):
        os.write(master,keys)
        drain()
    try:
        drain(1)
        assert b'LIBRARY' in output,bytes(output[-2000:])
        assert b'Sign in' in output
        send(b's')
        assert b'Changes save automatically' in output
        send(b'\t')
        send(b'\x1bOB')
        send(b'\r')
        assert b'SECTIONS' in output
        send(b'\x1bOR')
        assert b'Playback' in output
        send(b'word sync')
        assert b'Word sync' in output
        send(b'\r')
        assert json.loads((Path(temp)/'config/tmusic/settings.json').read_text())['word_sync'] is False
        send(b'\x1b')
        send(b'\x1b')
        send(b's')
        send(b'volume\r')
        send(b'80\r')
        assert json.loads((Path(temp)/'config/tmusic/settings.json').read_text())['volume']==80
        send(b'\x1b')
        send(b'\x1b')
        send(b'\t')
        assert b'Songs' in output
        send(b'\t')
        send(b'\x0b')
        assert b'Settings' in output
        send(b'\x1b')
        send(b'd')
        assert b'Offline downloads' in output
        baseline=len(output)
        drain(.8)
        assert len(output)-baseline<100, 'Idle popup repeatedly redrew the background (flicker)'
        send(b'\x1b')
        send(b'6')
        send(b'\x1b')
        send(b'5')
        send(b'\x1b')
        send(b'\x1b[19~')
        assert b'Check GitHub now' in output
        send(b'\x1b')
        send(b'g')
        assert b'Sharing:' in output
        send(b'\x1b')
        fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',8,25,0,0))
        import signal
        process.send_signal(signal.SIGWINCH)
        drain()
        assert b'enlarge' in output, bytes(output[-2000:])
        fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',32,110,0,0))
        process.send_signal(signal.SIGWINCH)
        drain()
        # Resize while overlays are open, including terminals too small to draw them.
        for keys in (b's', b'd', b'g', b'/', b'\x0b'):
            send(keys)
            for height,width in ((1,1),(10,35),(18,50),(24,80),(32,110)):
                fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',height,width,0,0))
                process.send_signal(signal.SIGWINCH)
                drain(.12)
                assert process.poll() is None,bytes(output[-2000:])
            send(b'\x1b')
        send(b'2')
        assert b'CINEMA' in output
        send(b'lv')
        for height,width in ((18,50),(24,80),(32,110)):
            fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',height,width,0,0))
            process.send_signal(signal.SIGWINCH)
            drain(.12)
            assert process.poll() is None
        send(b'\x1b')
        send(b'\x1bOP')
        assert b'Start playing music' in output
        send(b'\r')
        assert b'Type a song' in output
        send(b'\x1b')
        send(b'\x1b')
        send(b'\x1b[18~')
        send(b'p')
        send(b'Lyrics above\r')
        send(b'\r')
        assert b'Tab panel' in output
        send(b'\t\t')
        for height,width in ((18,50),(24,80),(32,110)):
            fcntl.ioctl(master,termios.TIOCSWINSZ,struct.pack('HHHH',height,width,0,0))
            process.send_signal(signal.SIGWINCH)
            drain(.12)
            assert process.poll() is None
        send(b'cccc')
        settings_path=Path(temp)/'config/tmusic/settings.json'
        send(b'\x1b[17~')
        send(b'Save layout profile\r')
        send(b'Desk\r')
        send(b'\x1b')
        saved=json.loads(settings_path.read_text())['layout_profiles']['Desk']
        send(b'\x1b[17~')
        send(b'Back to default\r')
        settings=json.loads(settings_path.read_text())
        assert settings['dock_browse']=={} and settings['layout_profiles']['Desk']==saved
        send(b'\x1b[17~')
        send(b'Load layout profile\r')
        send(b'\r')
        assert json.loads(settings_path.read_text())['dock_browse']==saved['dock_browse']
        send(b'\x1b[17~')
        send(b'Delete layout profile\r')
        send(b'\r')
        send(b'Confirm\r')
        send(b'\x1b')
        assert json.loads(settings_path.read_text())['layout_profiles']=={}
        send(b'?')
        send(b'All keyboard shortcuts\r')
        assert b'Keyboard shortcuts' in output
        send(b'\r')
        assert b'Change shortcut' in output
        send(b'\x1b[20~')  # F9 is unused by default.
        assert json.loads(settings_path.read_text())['key_play_pause']=='F9'
        send(b'\x1b')
        send(b'\x1b')
        send(b'q')
        process.wait(timeout=6)
        assert process.returncode==0,bytes(output[-2000:])
        assert b'Traceback' not in output
        print('Terminal startup, settings, navigation, resizing, layout profiles and clean exit passed')
    finally:
        if process.poll() is None:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired: process.kill()
        subprocess.run([sys.executable,'-m','tmusic','quit'],env=env,capture_output=True,timeout=10)
        os.close(master)
