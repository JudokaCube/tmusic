"""Optional desktop presence, media controls and listening services."""
import asyncio
import hashlib
import os
import shutil
import subprocess
import threading
import time
import webbrowser

import requests
from . import config, diagnostics


def secret(name, value=None):
    import keyring
    if value is not None:
        keyring.set_password('tmusic',name,value)
        return value
    return keyring.get_password('tmusic',name) or ''


class Scrobbler:
    def __init__(self, settings): self.settings = settings

    def lastfm(self, method, **params):
        params.update(method=method,api_key=self.settings['lastfm_api_key'])
        signature = ''.join(k+str(v) for k,v in sorted(params.items()))+self.settings['lastfm_api_secret']
        params.update(api_sig=hashlib.md5(signature.encode()).hexdigest(),format='json')
        response = requests.post('https://ws.audioscrobbler.com/2.0/',data=params,timeout=self.settings['network_timeout'])
        response.raise_for_status()
        data = response.json()
        if data.get('error'): raise ValueError(data.get('message','Last.fm request failed'))
        return data

    def start_lastfm(self):
        if not self.settings['lastfm_api_key'] or not self.settings['lastfm_api_secret']:
            raise ValueError('Set your Last.fm API key and secret in settings first')
        token = self.lastfm('auth.getToken')['token']
        webbrowser.open('https://www.last.fm/api/auth/?api_key='+self.settings['lastfm_api_key']+'&token='+token)
        return token

    def finish_lastfm(self, token):
        session = self.lastfm('auth.getSession',token=token)['session']
        secret('lastfm_session',session['key'])
        return 'Connected to Last.fm as '+session['name']

    def submit(self, item, timestamp=None):
        if not item: return
        try:
            if self.settings['listenbrainz']:
                token = secret('listenbrainz_token')
                if token:
                    listen = {'track_metadata':{'artist_name':item['artist'],'track_name':item['title'],
                        'release_name':item['album'],'additional_info':{'media_player':'tmusic','submission_client':'tmusic'}}}
                    if timestamp: listen['listened_at'] = timestamp
                    response = requests.post('https://api.listenbrainz.org/1/submit-listens',
                        headers={'Authorization':'Token '+token},
                        json={'listen_type':'single' if timestamp else 'playing_now','payload':[listen]},
                        timeout=self.settings['network_timeout'])
                    response.raise_for_status()
            if self.settings['lastfm']:
                session = secret('lastfm_session')
                if session:
                    params = dict(sk=session,artist=item['artist'],track=item['title'],album=item['album'],duration=int(item['duration']))
                    if timestamp: params['timestamp'] = timestamp
                    self.lastfm('track.scrobble' if timestamp else 'track.updateNowPlaying',**params)
        except Exception as exc: diagnostics.record('Scrobble failed',exc)


class Discord:
    def __init__(self, settings):
        self.settings = settings
        self.client = None
        self.client_id = None
        self.last = 0
        self.message = ''

    def update(self, status):
        enabled = self.settings['discord']
        ident = self.settings['discord_client_id']
        if self.client and (not enabled or ident != self.client_id): self.close()
        if not enabled: return
        if not ident.isdigit():
            self.message = 'Set a Discord application ID in Discord activity settings'
            return
        if time.monotonic()-self.last<15: return
        self.last = time.monotonic()
        try:
            if not self.client:
                from pypresence import Presence
                asyncio.set_event_loop(asyncio.new_event_loop())
                self.client = Presence(ident,connection_timeout=3,response_timeout=3)
                self.client.connect()
                self.client_id = ident
            item = status['track']
            if not item or status['status']=='Stopped' or (status['status']=='Paused' and not self.settings['discord_paused']):
                self.client.clear()
                return
            from pypresence.types import ActivityType
            payload = {'details':item['title'][:128] or 'Music','activity_type':ActivityType.LISTENING}
            state = []
            if self.settings['discord_artist'] and item['artist']: state.append(item['artist'])
            if self.settings['discord_album'] and item['album']: state.append(item['album'])
            if status['status']=='Paused': state.append('Paused')
            if state: payload['state'] = ' · '.join(state)[:128]
            if self.settings['discord_artwork'] and item['art'].startswith('https://'): payload['large_image'] = item['art']
            if self.settings['discord_time'] and status['status']=='Playing':
                payload['start'] = int(time.time()-status['position']/status['speed'])
                if status['duration']>status['position']:
                    payload['end'] = int(time.time()+(status['duration']-status['position'])/status['speed'])
            if self.settings['discord_link'] and not item.get('path'):
                payload['buttons'] = [{'label':'Listen on YouTube Music','url':'https://music.youtube.com/watch?v='+item['id']}]
            self.client.update(**payload)
            self.message = 'Discord activity connected'
        except Exception as exc:
            diagnostics.record('Discord unavailable',exc)
            self.close()
            self.message = 'Discord unavailable — open the desktop app to connect'

    def close(self):
        if self.client:
            try:
                self.client.clear()
                self.client.close()
            except Exception: pass
        self.client = None


class Integrations:
    def __init__(self, player):
        self.player = player
        self.settings = player.settings
        self.scrobbler = Scrobbler(self.settings)
        self.discord = Discord(self.settings)
        self.stop = threading.Event()
        self.mpris = None
        self.message = ''
        player.on_track = self.track
        player.on_scrobble = self.scrobbler.submit
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def track(self,item):
        if self.settings['notifications'] and shutil.which('notify-send'):
            subprocess.run(['notify-send','--app-name=tmusic','--',item['title'],item['artist']],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
        self.scrobbler.submit(item)

    def run(self):
        retry = 0
        while not self.stop.wait(.5):
            try:
                if self.settings['mpris'] and self.mpris is None and time.monotonic()>retry:
                    from .mpris import MPRIS
                    self.mpris = MPRIS(self.player)
                    retry = time.monotonic()+30
                elif not self.settings['mpris'] and self.mpris:
                    self.mpris.close()
                    self.mpris = None
                if self.mpris: self.mpris.update()
                self.discord.update(self.player.status())
            except Exception as exc:
                diagnostics.record('Desktop integration failed',exc)
                self.message = 'Media controls unavailable — check the desktop D-Bus session'
                retry = time.monotonic()+30
        self.discord.close()
        if self.mpris: self.mpris.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=4)
