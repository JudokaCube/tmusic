"""Optional desktop presence, media controls and listening services."""
import asyncio
import hashlib
import os
import shutil
import subprocess
import threading
import time
import webbrowser
from urllib.parse import urlencode

import requests
from . import config, diagnostics, discord_activity
from .scrobblers import ExternalScrobbler


def secret(name, value=None):
    import keyring
    if value is not None:
        keyring.set_password('tmusic',name,value)
        return value
    return keyring.get_password('tmusic',name) or ''


class Scrobbler:
    def __init__(self, settings):
        self.settings = settings
        self.messages = {}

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
        if not webbrowser.open('https://www.last.fm/api/auth/?'+urlencode({'api_key':self.settings['lastfm_api_key'],'token':token})):
            raise ValueError('Could not open the browser for Last.fm')
        return token

    def finish_lastfm(self, token):
        session = self.lastfm('auth.getSession',token=token)['session']
        secret('lastfm_session',session['key'])
        self.settings['lastfm'] = True
        config.save(self.settings)
        self.messages['Last.fm'] = 'Connected as '+session['name']
        return 'Connected to Last.fm as '+session['name']

    def submit(self, item, timestamp=None):
        if not item or self.settings['offline'] or self.settings.get('external_scrobbler','none') != 'none': return
        for name, enabled, submit in (('ListenBrainz',self.settings['listenbrainz'],self.listenbrainz),
                                      ('Last.fm',self.settings['lastfm'],self.submit_lastfm)):
            if not enabled: continue
            try:
                submit(item,timestamp)
                self.messages[name] = 'Scrobbled' if timestamp is not None else 'Now playing sent'
            except Exception as exc:
                self.messages[name] = str(exc)
                diagnostics.record(name+' submission failed',exc)

    def listenbrainz(self,item,timestamp):
        token = secret('listenbrainz_token')
        if not token: raise ValueError('Connect ListenBrainz in Account & integrations')
        listen = {'track_metadata':{'artist_name':item['artist'],'track_name':item['title'],
            'release_name':item.get('album',''),'additional_info':{'media_player':'tmusic','submission_client':'tmusic'}}}
        if timestamp is not None: listen['listened_at'] = int(timestamp)
        response = requests.post('https://api.listenbrainz.org/1/submit-listens',
            headers={'Authorization':'Token '+token},
            json={'listen_type':'single' if timestamp is not None else 'playing_now','payload':[listen]},
            timeout=self.settings['network_timeout'])
        response.raise_for_status()

    def submit_lastfm(self,item,timestamp):
        session = secret('lastfm_session')
        if not session: raise ValueError('Connect Last.fm in Account & integrations')
        params = dict(sk=session,artist=item['artist'],track=item['title'],album=item.get('album',''))
        if item.get('duration'): params['duration'] = int(item['duration'])
        if timestamp is not None: params['timestamp'] = int(timestamp)
        data = self.lastfm('track.scrobble' if timestamp is not None else 'track.updateNowPlaying',**params)
        result = data.get('scrobbles',{}).get('scrobble',{}) if timestamp is not None else data.get('nowplaying',{})
        if isinstance(result,list): result = result[0] if result else {}
        ignored = result.get('ignoredMessage',{})
        if str(ignored.get('code','0')) != '0':
            raise ValueError('Last.fm did not accept the track: '+ignored.get('#text','unknown reason'))


class Discord:
    def __init__(self, settings):
        self.settings=settings
        self.clients={}
        self.client_id=None
        self.last_scan=0
        self.last_sent=0
        self.preview_until=0
        self.signature=None
        self.message='Discord activity is off'

    def preview(self):
        self.preview_until=time.monotonic()+30
        self.signature=None

    def activity(self,status):
        item=status.get('track')
        if self.preview_until>time.monotonic():
            return {'type':2,'name':'tmusic','details':'tmusic connection test','state':'Activity preview — 30 seconds'}
        idle=not item or status['status']=='Stopped' or (status['status']=='Paused' and not self.settings['discord_paused'])
        values=discord_activity.fields(status,self.settings,idle)
        def expand(template): return discord_activity.expand(template,values)
        if idle:
            if not self.settings['discord_idle']: return None
            activity={'type':0,'name':expand(self.settings['discord_idle_name']) or 'tmusic'}
            details=self.settings['discord_idle_details']
            if self.settings['discord_idle_context']:
                context='offline' if self.settings['offline'] else 'search' if status.get('view')=='Search' else 'cinema' if status.get('view')=='Cinema' else None
                if context: details=self.settings['discord_idle_'+context]
            for field,template in [('details',details),('state',self.settings['discord_idle_state'])]:
                text=expand(template)
                if text: activity[field]=text
            buttons=discord_activity.buttons(self.settings,values,True)
            if buttons: activity['buttons']=buttons
            return activity
        activity={'type':2,'name':expand(self.settings['discord_name']) or 'tmusic',
                  'details':expand(self.settings['discord_details']) or item['title'][:128]}
        state=expand(self.settings['discord_state'])
        if status['status']=='Paused': state=(state+' · Paused').strip(' ·')
        if state: activity['state']=state
        if self.settings['discord_artwork'] and item['art'].startswith('https://'):
            activity['assets']={'large_image':item['art'],'large_text':item['album'][:128] or item['title'][:128]}
        if self.settings['discord_time'] and status['status']=='Playing':
            activity['timestamps']={'start':int(time.time()-status['position']/status['speed'])}
            if status['duration']>status['position']:
                activity['timestamps']['end']=int(time.time()+(status['duration']-status['position'])/status['speed'])
        buttons=discord_activity.buttons(self.settings,values)
        if buttons: activity['buttons']=buttons
        return activity

    def update(self,status):
        from .discord_rpc import Connection,sockets
        ident=self.settings['discord_client_id']
        if not self.settings['discord']:
            if self.clients: self.close()
            self.message='Discord activity is off'
            return
        if ident!=self.client_id:
            self.close()
            self.client_id=ident
            self.last_scan=0
        if not ident.isdigit():
            self.message='Enter a valid Discord application ID in settings'
            return
        added=False
        if time.monotonic()-self.last_scan>=5:
            self.last_scan=time.monotonic()
            for path in sockets():
                if path in self.clients: continue
                try:
                    self.clients[path]=Connection(path,ident)
                    added=True
                except Exception as exc:
                    diagnostics.record('Discord connection failed',exc)
                    self.message='Discord refused connection; check application ID and activity privacy settings'
        signature=(self.preview_until>time.monotonic(),status.get('status'),(status.get('track') or {}).get('id'),status.get('speed'),status.get('seeks'),status.get('queue_length'),status.get('index'),status.get('view'),
                   tuple((k,str(v)) for k,v in self.settings.items() if k.startswith('discord')))
        if self.clients and (added or signature!=self.signature or time.monotonic()-self.last_sent>=15):
            payload=self.activity(status)
            for path,client in list(self.clients.items()):
                try: client.update(payload)
                except Exception as exc:
                    diagnostics.record('Discord activity failed',exc)
                    self.message=str(exc) if isinstance(exc,RuntimeError) else 'Discord disconnected; reconnecting…'
                    client.close()
                    del self.clients[path]
            self.signature=signature
            self.last_sent=time.monotonic()
        if self.clients:
            if self.activity(status) is not None:
                self.message=f'Activity accepted by {len(self.clients)} Discord client(s)'
            else:
                self.message='Connected — play a song to share activity' if status.get('status')!='Paused' else 'Connected — paused activity is hidden by your setting'
        elif not self.message.startswith(('Discord refused','Discord rejected','Discord acknowledged')):
            self.message='No Discord connection. Open Discord, or enable arRPC in Vesktop settings.'

    def close(self):
        for client in self.clients.values():
            try: client.update(None)
            except Exception: pass
            client.close()
        self.clients.clear()
        self.signature=None


class Integrations:
    def __init__(self, player):
        self.player = player
        self.settings = player.settings
        self.scrobbler = Scrobbler(self.settings)
        self.external = ExternalScrobbler(self.settings)
        self.discord = Discord(self.settings)
        self.stop = threading.Event()
        self.mpris = None
        self.mpris_ready = threading.Event()
        self.mpris_refresh = threading.Event()
        self.message = ''
        player.on_track = self.track
        player.on_scrobble = self.scrobbler.submit
        self.thread = threading.Thread(target=self.run,daemon=True)
        self.thread.start()
        self.discord_thread=threading.Thread(target=self.run_discord,daemon=True)
        self.discord_thread.start()

    def run_discord(self):
        while not self.stop.wait(.25):
            try: self.discord.update(self.player.status())
            except Exception as exc: diagnostics.record('Discord worker failed',exc)
        self.discord.close()

    def track(self,item):
        if self.settings['notifications'] and shutil.which('notify-send'):
            try: subprocess.run(['notify-send','--app-name=tmusic','--',item['title'],item['artist']],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
            except (OSError,subprocess.TimeoutExpired) as exc: diagnostics.record('Notification failed',exc)
        self.scrobbler.submit(item)

    def refresh_media(self):
        self.mpris_ready.clear()
        self.mpris_refresh.set()
        if not self.mpris_ready.wait(8):
            raise ValueError('Desktop playback is unavailable. Run tmusic and Pano in the same desktop session, then retry.')

    def run(self):
        retry = 0
        while not self.stop.wait(.5):
            try:
                if self.mpris_refresh.is_set():
                    self.mpris_refresh.clear()
                    if self.mpris: self.mpris.close()
                    self.mpris = None
                    retry = 0
                if self.settings['mpris'] and self.mpris is None and time.monotonic()>retry:
                    from .mpris import MPRIS
                    self.mpris = MPRIS(self.player)
                    self.mpris_ready.set()
                    self.message = ''
                    retry = time.monotonic()+30
                elif not self.settings['mpris'] and self.mpris:
                    self.mpris.close()
                    self.mpris = None
                    self.mpris_ready.clear()
                if self.mpris: self.mpris.update()
                self.external.update()
            except Exception as exc:
                self.mpris_ready.clear()
                if self.mpris:
                    try: self.mpris.close()
                    except Exception: pass
                    self.mpris = None
                diagnostics.record('Desktop integration failed',exc)
                self.message = 'Media controls unavailable — check the desktop D-Bus session'
                retry = time.monotonic()+30
        if self.mpris: self.mpris.close()
        self.external.stop()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=4)
        self.discord_thread.join(timeout=4)
