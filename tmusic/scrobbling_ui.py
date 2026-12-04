"""Guided setup for built-in connections and optional desktop scrobblers."""
import ctypes.util
import curses
from pathlib import Path
import shutil
import subprocess
import threading
import webbrowser

from . import config, scrobblers


def desktop_dependency():
    if ctypes.util.find_library('webkitgtk-6.0'): return None
    try: release = Path('/etc/os-release').read_text().lower()
    except OSError: release = ''
    if 'arch' in release and shutil.which('pacman'):
        return ['sudo', 'pacman', '-S', '--needed', 'webkitgtk-6.0']
    if shutil.which('apt-get'): return ['sudo', 'apt-get', 'install', 'libwebkitgtk-6.0-4']
    if shutil.which('dnf'): return ['sudo', 'dnf', 'install', 'webkitgtk6.0']
    raise ValueError('Pano needs WebKitGTK 6 for sign-in. Install that package for your distribution, then retry.')


class ScrobblingUI:
    def install_scrobbler(self, app):
        if scrobblers.executable(app): return True
        if self.settings['offline']:
            self.message('Offline mode', 'Go online to install a scrobbler.'); return False
        cancel = threading.Event()
        progress = ['Preparing download…']
        future = self.player.pool.submit(scrobblers.install, app, cancel, lambda text:progress.__setitem__(0, text))
        try:
            while not future.done() and self.running:
                self.draw(present=False)
                self.put(5, progress[0], curses.A_BOLD)
                self.put(7, 'Official download · Installed for your user only · Esc cancels')
                self.screen.refresh()
                if self.key() == '\x1b': cancel.set(); return False
            if not self.running: cancel.set(); return False
            return bool(future.result())
        finally:
            if not future.done(): cancel.set()

    def install_desktop_dependency(self, command):
        # Package managers need the real terminal for their normal password/review prompts.
        curses.def_prog_mode(); curses.endwin()
        try:
            print('Pano needs WebKitGTK for its sign-in window. Installing with your package manager.\n', flush=True)
            result = subprocess.run(command, check=False)
            if result.returncode: raise ValueError('Desktop dependency installation was cancelled or failed. Retry when ready.')
        except KeyboardInterrupt:
            raise ValueError('Desktop dependency installation cancelled.') from None
        finally:
            curses.reset_prog_mode(); self.configure(); self.screen.clear()

    def use_external_scrobbler(self, app):
        manager = self.integrations.external
        with manager.lock:
            previous = {key:self.settings[key] for key in ('external_scrobbler','mpris')}
            self.apply_settings({'external_scrobbler':app, 'mpris':True})
            try: manager.open(app)
            except Exception:
                self.apply_settings(previous)
                raise
        if app == 'pano':
            self.connect_pano()
            self.message('Finish in Pano', 'Sign into Last.fm or ListenBrainz in Pano. tmusic is connecting automatically; check the status notice when setup finishes. Built-in submissions are paused. Close other scrobblers to avoid duplicates. Pano runs separately, including when tmusic is offline or closed.')
        else:
            self.message('Rescrobbled started', 'It will watch tmusic while the app is open. Built-in submissions are paused. Check your listening history to confirm the connection. Stop other scrobblers to avoid duplicates.')

    def setup_pano(self):
        if self.settings['offline']:
            self.message('Offline mode', 'Go online to set up an external scrobbler.'); return
        installed = bool(scrobblers.executable('pano'))
        description = 'Free Last.fm / ListenBrainz sign-in; no personal Last.fm API key. '
        description += 'Opens a separate desktop app. Built-in submissions pause while selected.'
        description += ' Installs WebKitGTK if needed for sign-in.'
        pick = self.menu('Pano Scrobbler', [('Open and use' if installed else 'Install and use')+' Pano Scrobbler', 'Read setup help'],
                         description=lambda i:description if i == 0 else 'Official Pano setup and troubleshooting.')
        if pick == 1: webbrowser.open('https://github.com/kawaiiDango/pano-scrobbler/blob/main/faq.md'); return
        if pick is None: return
        dependency = desktop_dependency()
        if dependency: self.install_desktop_dependency(dependency)
        if self.install_scrobbler('pano'): self.use_external_scrobbler('pano')

    def setup_rescrobbled(self):
        if self.settings['offline']:
            self.message('Offline mode', 'Go online to set up an external scrobbler.'); return
        from .integrations import secret
        pick = self.menu('Rescrobbled · installs automatically if needed',
                         ['ListenBrainz · free user token', 'Last.fm · your own API key'],
                         description=lambda i: 'Lightweight background scrobbler. Watches tmusic only; no separate window.' if i == 0 else
                         'Requires a connected Last.fm account and your own API key. Existing keys scrobble free; creating a new key requires Pro.')
        if pick is None: return
        if pick == 0:
            token = secret('listenbrainz_token')
            if not token:
                webbrowser.open('https://listenbrainz.org/profile/')
                token = self.prompt('ListenBrainz user token', secret=True)
            if not token: return
            credentials = {'token':token}
        else:
            session = secret('lastfm_session')
            if not all((session, self.settings['lastfm'], self.settings['lastfm_api_key'], self.settings['lastfm_api_secret'])):
                self.message('Connect Last.fm first', 'Use Connect Last.fm with your own API key, approve it in the browser, then Finish Last.fm connection. Return here afterwards.')
                return
            credentials = {'api_key':self.settings['lastfm_api_key'], 'api_secret':self.settings['lastfm_api_secret'], 'session':session}
        if not self.install_scrobbler('rescrobbled'): return
        with self.integrations.external.lock:
            self.integrations.external.stop()
            scrobblers.configure_rescrobbled('listenbrainz' if pick == 0 else 'lastfm', **credentials)
        self.use_external_scrobbler('rescrobbled')

    def connect_pano(self):
        if self.settings['offline']:
            self.message('Offline mode', 'Go online to connect Pano.'); return
        self.apply_settings({'mpris':True})
        def connect():
            self.integrations.refresh_media()
            result = scrobblers.connect_pano()
            # Reannounce after enabling Pano so its app list receives a fresh player event.
            self.integrations.refresh_media()
            return result
        def connected(result):
            self.apply_settings({'external_scrobbler':'pano','mpris':True})
            self.integrations.external.message = result
            self.message('Pano connection', result)
        self.background(connect, connected)

    def use_builtin_scrobbling(self, message):
        previous = self.settings['external_scrobbler']
        self.apply_settings({'external_scrobbler':'none'})
        self.integrations.external.stop()
        self.notice = message
        if previous == 'pano': self.message('Built-in scrobbling connected', 'Close Pano separately to avoid duplicate plays.')

    def external_scrobbler_menu(self):
        app = self.settings['external_scrobbler']
        name = scrobblers.APPS[app][0] if app != 'none' else 'Built-in connections'
        pick = self.menu('Scrobbling · '+name, ['Open selected scrobbler', 'Use built-in connections', 'Show connection status'],
                         description=lambda i: ['Reopen the selected external app without reinstalling.',
                                                'Stops tmusic’s Rescrobbled process. Close Pano separately to prevent duplicate plays.',
                                                'Shows launch status. External services confirm submissions in their own app or website.'][i])
        if pick == 0:
            if app == 'none': self.message('Built-in connections', 'Choose Connect Last.fm, Connect ListenBrainz, or Set up an external scrobbler in settings.')
            else: self.integrations.external.open(app)
        elif pick == 1:
            self.apply_settings({'external_scrobbler':'none'})
            self.integrations.external.stop()
            self.message('Built-in connections selected', 'Your Last.fm and ListenBrainz switches now control submissions. Close Pano or other external scrobblers to avoid duplicates.')
        elif pick == 2: self.message('External scrobbler', self.integrations.external.message)
