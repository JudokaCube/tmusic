"""Attach a terminal to the playback process without restarting music."""
import array
import curses
import json
import os
import select
import socket
import struct
import subprocess
import sys
import time

from .control import runtime_dir, request


def start():
    try:
        request('status',timeout=2)
        for _ in range(150):
            if (runtime_dir()/'terminal.sock').exists(): return
            time.sleep(.04)
        raise RuntimeError('The player is running but its terminal is unavailable. Restart tmusic.')
    except RuntimeError as exc:
        if str(exc) != 'tmusic is not running': raise
    subprocess.Popen([sys.executable,'-m','tmusic','daemon'],stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    for _ in range(150):
        if (runtime_dir()/'terminal.sock').exists():
            try: request('status');return
            except RuntimeError: pass
        time.sleep(.04)
    raise RuntimeError('Could not start playback. Run tmusic doctor.')


def attach(settings_only=False):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('An interactive terminal is required')
    import termios
    terminal_state=termios.tcgetattr(0)
    start()
    try:
        with socket.socket(socket.AF_UNIX) as channel:
            channel.connect(str(runtime_dir()/'terminal.sock'))
            payload=json.dumps({'settings':settings_only,'term':os.environ.get('TERM','xterm-256color')}).encode()
            channel.sendmsg([payload],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[0,1]))])
            # Keep the terminal owner alive so closing its window detaches the UI.
            result=channel.recv(4096)
            if result.startswith(b'error:'): raise RuntimeError(result[6:].decode())
    finally:
        try: termios.tcsetattr(0,termios.TCSADRAIN,terminal_state)
        except termios.error: pass  # The terminal may already have been closed.


def prepare_screen(screen):
    # ncurses retains its previous screen across endwin/initscr. A newly
    # attached terminal has no copy of that screen, even at the same size.
    size=os.get_terminal_size(0)
    curses.resizeterm(max(1,size.lines),max(1,size.columns))
    screen.clearok(True)
    screen.erase()
    screen.touchwin()
    screen.refresh()


class TerminalServer:
    def __init__(self,runtime):
        self.runtime=runtime
        self.path=runtime_dir()/'terminal.sock'
        self.path.unlink(missing_ok=True)
        self.server=socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path));self.path.chmod(0o600)
        self.server.listen(2);self.server.settimeout(.5)

    def run(self):
        while not self.runtime.stop.is_set():
            try: channel,_=self.server.accept()
            except socket.timeout: continue
            with channel:
                self.serve(channel)

    def serve(self,channel):
        fds=[];saved=[]
        try:
            channel.settimeout(3)
            _,uid,_=struct.unpack('3i',channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=os.getuid(): raise ValueError('Terminal belongs to another user')
            payload,ancillary,flags,_=channel.recvmsg(4096,socket.CMSG_SPACE(8))
            for level,kind,data in ancillary:
                if level==socket.SOL_SOCKET and kind==socket.SCM_RIGHTS:
                    values=array.array('i');values.frombytes(data[:len(data)//values.itemsize*values.itemsize]);fds.extend(values)
            if len(fds)!=2 or flags & (socket.MSG_TRUNC|socket.MSG_CTRUNC) or not all(os.isatty(fd) for fd in fds):
                raise ValueError('Invalid terminal attachment')
            options=json.loads(payload)
            term=options.get('term','xterm-256color')
            if not isinstance(term,str) or not term or len(term)>80 or not all(c.isalnum() or c in '-_+.' for c in term):
                raise ValueError('Invalid terminal type')
            os.environ['TERM']=term
            for dest,fd in enumerate(fds): saved.append(os.dup(dest));os.dup2(fd,dest)
            channel.setblocking(False)
            def run(screen):
                prepare_screen(screen)
                from .ui import UI
                app=UI(screen,self.runtime.player,self.runtime.integrations)
                original=app.poll
                def check_terminal():
                    if self.runtime.stop.is_set(): app.running=False
                    if select.select([channel],[],[],0)[0]:
                        try:
                            if not channel.recv(1,socket.MSG_PEEK): app.running=False
                        except OSError: app.running=False
                    size=os.get_terminal_size(0)
                    if screen.getmaxyx()!=(size.lines,size.columns):
                        curses.resizeterm(max(1,size.lines),max(1,size.columns))
                        screen.clearok(True);screen.erase();screen.touchwin()
                    # Reject another window promptly while this one is attached.
                    if select.select([self.server],[],[],0)[0]:
                        other,_=self.server.accept()
                        with other: other.sendall(b'error:tmusic is already open in another terminal')
                app.check_terminal=check_terminal
                def poll():
                    check_terminal()
                    if app.running: original()
                app.poll=poll
                try:
                    if options.get('settings'): app.settings_menu()
                    else: app.run()
                finally:
                    app.visuals.close()
                if getattr(app,'quit_fully',False): self.runtime.stop.set()
            curses.use_env(False)
            curses.wrapper(run)
            try: channel.sendall(b'done')
            except OSError: pass
        except Exception as exc:
            from . import diagnostics
            diagnostics.record('Terminal connection failed',exc)
            try: channel.sendall(b'error:Could not attach the terminal. Try restarting tmusic.')
            except OSError: pass
        finally:
            for dest,fd in enumerate(saved): os.dup2(fd,dest);os.close(fd)
            for fd in fds: os.close(fd)

    def close(self):
        self.server.close();self.path.unlink(missing_ok=True)
