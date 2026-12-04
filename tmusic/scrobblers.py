"""Install and launch optional scrobblers from their official releases."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import tarfile
import threading
import time

import requests
from . import config

APPS = {
    'pano': ('Pano Scrobbler', 'kawaiiDango/pano-scrobbler', 'pano-scrobbler'),
    'rescrobbled': ('Rescrobbled', 'InputUsername/rescrobbled', 'rescrobbled'),
}
MAX_DOWNLOAD = 200 * 1024 * 1024


def app_path(app):
    return config.STATE / 'scrobblers' / app / ('portable/pano-scrobbler' if app == 'pano' else 'rescrobbled')


def executable(app):
    path = app_path(app)
    if path.is_file() and os.access(path, os.X_OK): return str(path)
    return shutil.which(APPS[app][2])


def asset_name(app):
    if platform.system() != 'Linux': raise ValueError('These scrobblers currently require Linux.')
    arch = platform.machine().lower()
    if app == 'pano' and arch in ('x86_64', 'amd64', 'aarch64', 'arm64'):
        return 'pano-scrobbler-linux-'+('x64' if arch in ('x86_64', 'amd64') else 'arm64')+'.tar.zst'
    if app == 'rescrobbled' and arch in ('x86_64', 'amd64'): return 'rescrobbled'
    raise ValueError('No official prebuilt download for this CPU. Install '+APPS[app][0]+' with your package manager, then retry.')


def install(app, cancel, progress=lambda text: None):
    """Download to a private temporary file and publish only verified executables."""
    existing = executable(app)
    if existing: return existing
    name = asset_name(app)
    repo = APPS[app][1]
    progress('Checking the official '+APPS[app][0]+' release…')
    with requests.get('https://api.github.com/repos/'+repo+'/releases/latest', timeout=(10, 20),
                      headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'tmusic'}) as response:
        response.raise_for_status()
        assets = response.json().get('assets', [])
    asset = next((a for a in assets if a.get('name') == name), None)
    if not asset: raise ValueError('The official release has no compatible download. Try your package manager.')
    url, digest, size = asset.get('browser_download_url', ''), asset.get('digest', ''), asset.get('size', 0)
    if not url.startswith('https://github.com/'+repo+'/releases/download/'):
        raise ValueError('The release returned an unexpected download address.')
    if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('This release has no SHA-256 checksum. Install it through your package manager instead.')
    if not isinstance(size, int) or not 0 < size <= MAX_DOWNLOAD:
        raise ValueError('The download size is invalid or too large.')
    if cancel.is_set(): return None
    target = app_path(app)
    parent = target.parent.parent if app == 'pano' else target.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.download-', dir=parent)
    try:
        checksum = hashlib.sha256(); received = 0; deadline = time.monotonic()+300
        with os.fdopen(fd, 'wb') as output:
            with requests.get(url, stream=True, timeout=(10, 10)) as response:
                response.raise_for_status()
                for chunk in response.iter_content(256*1024):
                    if cancel.is_set(): return None
                    if time.monotonic() > deadline: raise ValueError('Download timed out. Try again.')
                    received += len(chunk)
                    if received > size: raise ValueError('The download exceeded its expected size.')
                    checksum.update(chunk); output.write(chunk)
                    progress('Downloading '+APPS[app][0]+': '+str(received*100//size)+'% · Esc cancels')
            output.flush(); os.fsync(output.fileno())
        if received != size or checksum.hexdigest() != digest[7:]:
            raise ValueError('Download verification failed. Nothing was installed; retry the download.')
        if cancel.is_set(): return None
        if app == 'pano':
            progress('Unpacking Pano Scrobbler…')
            if not unpack_pano(temporary, target, cancel): return None
        else:
            os.chmod(temporary, 0o700)
            os.replace(temporary, target)
        return str(target)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def unpack_pano(archive, target, cancel):
    import zstandard
    parent = target.parent.parent
    with tempfile.TemporaryDirectory(prefix='.unpack-', dir=parent) as temporary:
        folder = Path(temporary)/'portable'
        folder.mkdir(mode=0o700)
        size = count = 0
        with open(archive, 'rb') as source, zstandard.ZstdDecompressor().stream_reader(source) as reader:
            with tarfile.open(fileobj=reader, mode='r|') as bundle:
                for member in bundle:
                    if cancel.is_set(): return False
                    count += 1; size += member.size
                    if count > 10000 or size > 1024*1024*1024:
                        raise ValueError('The portable archive is too large.')
                    # data_filter rejects paths/links outside the private extraction directory.
                    bundle.extract(member, folder, filter='data')
        command = folder/'pano-scrobbler'
        if not command.is_file() or command.is_symlink():
            raise ValueError('The portable archive has no Pano executable.')
        command.chmod(0o700)
        if cancel.is_set(): return False
        if target.parent.exists():
            raise ValueError('An incomplete Pano installation already exists. Remove its portable folder and retry.')
        folder.rename(target.parent)
        return True


def private_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            handle.write(text); handle.flush(); os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def rescrobbled_root():
    return config.ROOT / 'external-scrobblers'


def configure_rescrobbled(service, *, token='', api_key='', api_secret='', session=''):
    """Keep tmusic's configuration separate from any existing Rescrobbled setup."""
    folder = rescrobbled_root() / 'rescrobbled'
    content = 'player-whitelist = ["^tmusic$", "^org\\\\.mpris\\\\.MediaPlayer2\\\\.tmusic$"]\n'
    content += 'use-track-start-timestamp = true\n'
    if service == 'listenbrainz':
        if not token.strip(): raise ValueError('Enter your ListenBrainz user token first.')
        content += 'listenbrainz-token = '+json.dumps(token.strip())+'\n'
    elif service == 'lastfm':
        if not all((api_key, api_secret, session)): raise ValueError('Connect Last.fm with your own API key first, then choose Rescrobbled again.')
        content += 'lastfm-key = '+json.dumps(api_key)+'\nlastfm-secret = '+json.dumps(api_secret)+'\n'
        private_text(folder/'session', session)
    else: raise ValueError('Unknown listening service.')
    private_text(folder/'config.toml', content)


def pano_running():
    """Probe without sending a command that might raise Pano's window."""
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
            probe.settimeout(.2)
            probe.connect('\0pano-scrobbler-ipc')
            _,uid,_=struct.unpack('3i',probe.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            return uid==os.getuid()
    except OSError: return False


def connect_pano(timeout=12):
    """Wait for Pano's desktop IPC, then use its supported automation commands."""
    command = executable('pano')
    if not command: raise ValueError('Set up Pano Scrobbler first.')
    deadline = time.monotonic()+timeout
    while True:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(.5)
                probe.connect('\0pano-scrobbler-ipc')
                _, uid, _ = struct.unpack('3i', probe.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != os.getuid(): raise ValueError('Pano is running under a different user. Open it in your desktop session.')
            break
        except OSError:
            if time.monotonic() >= deadline:
                raise ValueError('Pano is not ready. Open Pano, finish signing in, then choose Connect tmusic to Pano again.') from None
            time.sleep(.2)
    for args in (['--allowlist','org.mpris.MediaPlayer2.tmusic'], ['--scrobbler-on']):
        result = subprocess.run([command]+args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=8)
        if result.returncode: raise ValueError('Pano did not accept the setup command. Update Pano and retry.')
    return 'tmusic enabled in Pano. Play a song and reopen Pano’s app list. Sign into Last.fm or ListenBrainz in Pano to save plays.'


class ExternalScrobbler:
    """Own only the Rescrobbled process started by tmusic; Pano remains a desktop app."""
    def __init__(self, settings):
        self.settings = settings
        self.process = None
        self.signature = None
        self.message = 'No external scrobbler opened'
        self.lock = threading.RLock()
        self.pano_process = None

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try: self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill(); self.process.wait(timeout=2)
            self.process = None

    def open(self, app, background=False):
        with self.lock:
            if self.settings['offline']: raise ValueError('Go online before opening an external scrobbler.')
            self.stop()
            command = executable(app)
            if not command: raise ValueError('Choose Set up '+APPS[app][0]+' in settings to install it first.')
            env = dict(os.environ)
            if app == 'rescrobbled':
                if not (rescrobbled_root()/'rescrobbled/config.toml').is_file():
                    raise ValueError('Set up Rescrobbled in settings first.')
                # Explicitly isolate credentials/configuration from an existing installation.
                env['XDG_CONFIG_HOME'] = str(rescrobbled_root())
                for key in ('LASTFM_KEY', 'LASTFM_SECRET', 'LISTENBRAINZ_TOKEN', 'FILTER_SCRIPT', 'MIN_PLAY_TIME', 'USE_TRACK_START_TIMESTAMP'):
                    env.pop(key, None)
                self.process = subprocess.Popen([command], env=env, stdin=subprocess.DEVNULL,
                                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.message = 'Rescrobbled started for tmusic. Check your listening history to confirm submissions.'
            else:
                if background and (pano_running() or self.pano_process and self.pano_process.poll() is None):
                    self.message='Pano is already running'
                    self.signature=(app,self.settings['scrobbler_autostart'],self.settings['offline'])
                    return
                args = [command]+(['--minimized'] if background else [])
                self.pano_process = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL,
                                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.message = 'Pano is running in the tray' if background else 'Pano opened. Sign in there and enable tmusic in its app list.'
            self.signature = (app, self.settings['scrobbler_autostart'], self.settings['offline'])

    def update(self):
        with self.lock:
            signature = (self.settings['external_scrobbler'], self.settings['scrobbler_autostart'], self.settings['offline'])
            if signature != self.signature:
                previous = self.signature
                self.signature = signature
                app, autostart, offline = signature
                if app != 'rescrobbled' or offline: self.stop()
                if app != 'none' and autostart and not offline and (previous is None or previous[0] != app or not previous[1] or previous[2]):
                    try: self.open(app,background=True)
                    except Exception: self.message = 'Could not open '+APPS[app][0]+'. Run its setup again in settings.'
            if self.process and self.process.poll() is not None:
                self.message = 'Rescrobbled stopped. Check its connection in settings and reopen it.'
                self.process = None
            if self.pano_process and self.pano_process.poll() is not None:
                if self.pano_process.returncode == 1:
                    self.message = 'Pano may already be open. Check its window; if missing, run Set up Pano Scrobbler again.'
                elif self.pano_process.returncode:
                    self.message = 'Pano could not start. Check its desktop dependencies using Set up Pano Scrobbler.'
                self.pano_process = None
