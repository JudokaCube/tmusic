"""YouTube Music browsing, direct audio resolution, account and lyric services."""
import hashlib
import json
import math
import threading
import time
import webbrowser
from functools import partial
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import requests
from . import config, lyrics, matching


def metadata_name(value):
    """Read names from the different metadata shapes returned by YouTube."""
    if isinstance(value, str): return value
    if isinstance(value, list): return ', '.join(filter(None, (metadata_name(v) for v in value)))
    if isinstance(value, dict):
        return metadata_name(value.get('name') or value.get('text') or value.get('runs') or '')
    return ''


def track(item):
    """Normalize provider metadata without retaining playable, signed stream URLs."""
    artists = item.get('artists') or []
    album = item.get('album') or {}
    thumbs = item.get('thumbnails') or item.get('thumbnail') or []
    if isinstance(thumbs,dict): thumbs = thumbs.get('thumbnails',[])
    duration = item.get('duration_seconds') or item.get('lengthSeconds') or 0
    if not duration and (item.get('duration') or item.get('length')):
        try:
            for part in (item.get('duration') or item['length']).split(':'):
                duration = duration * 60 + int(part)
        except (ValueError, AttributeError):
            duration = 0
    try: duration=float(duration)
    except (ValueError,TypeError): duration=0
    if not math.isfinite(duration) or duration<0: duration=0
    thumbs=[thumb for thumb in thumbs if isinstance(thumb,dict) and isinstance(thumb.get('url'),str)] if isinstance(thumbs,list) else []
    author = metadata_name(item.get('author'))
    return dict(id=item.get('videoId') or item.get('id') or '',
                title=metadata_name(item.get('title') or item.get('name')) or 'Untitled',
                artist=metadata_name(artists) or author,
                album=metadata_name(album),
                duration=float(duration), art=thumbs[-1]['url'] if thumbs else '',
                kind=item.get('resultType') or ('songs' if item.get('videoId') else 'collection'),
                browse_id=item.get('browseId') or item.get('playlistId') or '',
                explicit=bool(item.get('isExplicit')), raw=item)


class QuietLogger:
    def debug(self, message): pass
    def info(self, message): pass
    def warning(self, message): pass
    def error(self, message): pass


class Service:
    def __init__(self, settings):
        self.settings = settings
        self.lock = threading.RLock()
        self._api = None
        self.signature = None
        self.local = threading.local()
        self.streams = {}
        self.resolving = {}
        self.auth_generation = 0
        self.auth_lock = threading.RLock()
        self.refresh_lock = threading.Lock()
        self.refresh_attempts = {}
        self.renew_attempts = {}

    def session(self):
        session = requests.Session()
        session.request = partial(session.request,timeout=self.settings['network_timeout'])
        return session

    @property
    def account_path(self):
        return config.ROOT/'accounts'/self.settings['account']

    def api(self):
        from ytmusicapi import YTMusic, OAuthCredentials
        auth = self.account_path/'auth.json'
        try:
            stat=auth.stat(); revision=(stat.st_mtime_ns,stat.st_size)
        except FileNotFoundError: revision=None
        signature = tuple(self.settings[k] for k in ('account','language','country','network_timeout','oauth_client_id','oauth_client_secret'))+(self.auth_generation,revision)
        if getattr(self.local,'signature',None)!=signature:
            creds = None
            if auth.exists() and 'access_token' in config.read_json(auth,{}):
                creds = OAuthCredentials(self.settings['oauth_client_id'],self.settings['oauth_client_secret'])
            self.local.api = YTMusic(str(auth) if auth.exists() else None,oauth_credentials=creds,
                language=self.settings['language'],location=self.settings['country'],requests_session=self.session())
            self.local.signature = signature
            if auth.exists() and creds is None:
                api=self.local.api
                generation=self.auth_generation
                def remember_cookies(response,*_,**__):
                    if response.status_code>=400 or not response.cookies: return
                    from http.cookies import SimpleCookie
                    from ytmusicapi.helpers import sapisid_from_cookie
                    with self.auth_lock:
                        if self.account_path/'auth.json'!=auth or generation!=self.auth_generation: return
                        saved=config.read_json(auth,{})
                        original=api.base_headers.get('cookie','')
                        if saved.get('cookie')!=original: return
                        jar=SimpleCookie();jar.load(original)
                        changed=False
                        for cookie in response.cookies:
                            if cookie.domain.lstrip('.') not in ('youtube.com','music.youtube.com'): continue
                            if cookie.path not in ('/',''): continue
                            if cookie.is_expired(): continue
                            if cookie.name not in jar or jar[cookie.name].value!=cookie.value:
                                jar[cookie.name]=cookie.value;changed=True
                        if changed:
                            header='; '.join(m.OutputString() for m in jar.values())
                            saved['cookie']=header
                            config.write_json(auth,saved)
                            api.base_headers['cookie']=header
                            api.sapisid=sapisid_from_cookie(header)
                api._session.hooks['response'].append(remember_cookies)
        return self.local.api

    def call(self,method,*args,**kwargs):
        if self.settings['offline']: raise ValueError('Offline mode is on — open Downloads or Local music')
        account=self.settings['account']
        generation=self.auth_generation
        try:
            return getattr(self.api(),method)(*args,**kwargs)
        except Exception as exc:
            from ytmusicapi.exceptions import YTMusicServerError
            rejected=(isinstance(exc,requests.HTTPError) and exc.response is not None and exc.response.status_code in (401,403)) or (
                isinstance(exc,YTMusicServerError) and str(exc).startswith(('Server returned HTTP 401:', 'Server returned HTTP 403:')))
            if not rejected or not self.connected(): raise
            # A timeout or server outage must never discard a saved account.
            if not self.settings.get('session_reconnect',True):
                raise ValueError('YouTube rejected the session. Open Account to reconnect.') from None
            with self.refresh_lock:
                if self.settings['account']!=account: raise ValueError('Account changed. Please retry.') from None
                if not self.connected(): raise ValueError('Account disconnected.') from None
                auth=config.read_json(self.account_path/'auth.json',{})
                if 'access_token' in auth:
                    raise ValueError('Google rejected the OAuth session. Reconnect from Account → Google OAuth.') from None
                if generation==self.auth_generation:
                    now=time.monotonic()
                    if now-self.refresh_attempts.get(account,float('-inf'))<60:
                        raise ValueError('YouTube rejected the session. Check your browser login, then reconnect from Account.') from None
                    self.refresh_attempts[account]=now
                    source=config.read_json(self.account_path/'browser.json',{})
                    try:
                        self.connect_browser(source.get('browser'),source.get('profile'),expected=source if source.get('channelHandle') else auth,guard=(account,generation))
                    except Exception:
                        raise ValueError('Could not renew the YouTube session. Your saved account is unchanged. Sign in to YouTube Music in your browser, then reconnect from Account.') from None
            # Only repeat reads: never duplicate playlist edits or ratings.
            if not method.startswith(('get_', 'search')):
                raise ValueError('Session renewed. Please try that action again.') from None
            return getattr(self.api(),method)(*args,**kwargs)

    def renew_session(self):
        """Refresh saved browser cookies without interrupting playback or sign-in."""
        if self.settings['offline'] or not self.settings.get('session_reconnect', True): return
        account, generation = self.settings['account'], self.auth_generation
        source = config.read_json(self.account_path/'browser.json', {})
        auth = config.read_json(self.account_path/'auth.json', {})
        if not source or not auth or 'access_token' in auth: return
        if not self.refresh_lock.acquire(blocking=False): return
        try:
            now = time.monotonic()
            if now-self.renew_attempts.get(account, float('-inf')) < 1800: return
            self.renew_attempts[account] = now
            self.connect_browser(source.get('browser'), source.get('profile'),
                expected=source if source.get('channelHandle') else auth, guard=(account,generation))
        except Exception:
            # Browser may be closed or locked. Keep the working saved session.
            pass
        finally:
            self.refresh_lock.release()

    def connected(self):
        return (self.account_path/'auth.json').exists()

    def login_browser(self,cancel=None,progress=None):
        from .browser_login import sign_in
        return sign_in(self,cancel,progress)

    def connect_browser(self,browser=None,profile=None,cancel=None,expected=None,guard=None):
        if guard and guard!=(self.settings['account'],self.auth_generation):
            raise InterruptedError('Account changed during sign-in')
        account_path=self.account_path
        account=self.settings['account']
        generation=self.auth_generation
        from yt_dlp.cookies import extract_cookies_from_browser, YDLLogger
        if not browser:
            from .browser_login import detect
            browser,detected_profile=detect(self.settings)
            profile=profile or detected_profile
        from yt_dlp import YoutubeDL
        from ytmusicapi import YTMusic
        with YoutubeDL({'logger': QuietLogger(), 'quiet': True}) as ydl:
            jar = extract_cookies_from_browser(browser,
                profile=profile or self.settings['browser_profile'] or None, logger=YDLLogger(ydl))
        # Scope cookies exactly as a browser would for this API URL. Joining
        # every YouTube cookie also sends unrelated path-specific tokens and
        # can exceed the server's header limit.
        from yt_dlp.cookies import YoutubeDLCookieJar
        from http.cookies import SimpleCookie
        from ytmusicapi.helpers import initialize_headers
        cookies=[c for c in jar if c.domain.lstrip('.') in ('youtube.com','music.youtube.com') and not c.is_expired()]
        saved=YoutubeDLCookieJar(str(account_path/'cookies.txt'))
        for cookie in cookies: saved.set_cookie(cookie)
        target=requests.Request('POST','https://music.youtube.com/youtubei/v1/account/account_menu').prepare()
        cookie_header=requests.cookies.get_cookie_header(saved,target) or ''
        parsed=SimpleCookie();parsed.load(cookie_header)
        if '__Secure-3PAPISID' not in parsed:
            from .browser_login import SessionNotReady
            raise SessionNotReady('Open music.youtube.com in a normal browser window and sign in there. Google sign-in alone may not create a YouTube session.')
        headers=dict(initialize_headers())
        headers.pop('content-encoding',None)
        headers.update(cookie=cookie_header,authorization='SAPISIDHASH placeholder')
        headers['x-goog-authuser']='0'
        # Validate before replacing an existing account.
        api = YTMusic(headers, requests_session=self.session())
        info = api.get_account_info()
        # A browser can switch Google accounts independently of tmusic.
        if expected:
            handle=expected.get('channelHandle')
            if handle:
                same=handle==info.get('channelHandle')
            else:
                old=SimpleCookie();old.load(expected.get('cookie',''))
                same=bool(old.get('__Secure-3PAPISID') and old['__Secure-3PAPISID'].value==parsed['__Secure-3PAPISID'].value)
            if not same: raise ValueError('Browser account changed. Reconnect explicitly from Account.')
        with self.auth_lock:
            if cancel and cancel.is_set(): raise InterruptedError('Sign-in cancelled')
            if account!=self.settings['account'] or generation!=self.auth_generation:
                raise InterruptedError('Account changed during sign-in')
            config.write_json(account_path/'auth.json', headers)
            path = account_path/'cookies.txt'
            path.touch(mode=0o600)
            path.chmod(0o600)
            saved.save(ignore_discard=True, ignore_expires=True)
            config.write_json(account_path/'browser.json',dict(browser=browser,profile=str(profile or ''),channelHandle=info.get('channelHandle')))
            self._api = None
            self.auth_generation += 1
        return 'Connected ' + info.get('accountName', account)

    def oauth(self, cancel=None, progress=None):
        import threading
        from urllib.parse import urlencode
        from ytmusicapi import OAuthCredentials
        from ytmusicapi.auth.oauth import RefreshingToken
        if not self.settings['oauth_client_id'] or not self.settings['oauth_client_secret']:
            raise ValueError('OAuth needs your own Google client ID and secret. Add them in Settings → Account. Choose a TV / limited-input client in Google Cloud. Browser sign-in does not need these credentials.')
        account_path=self.account_path
        generation=self.auth_generation
        cancel = cancel or threading.Event()
        report = progress or print
        if cancel.is_set(): raise InterruptedError('Sign-in cancelled')
        credentials = OAuthCredentials(self.settings['oauth_client_id'], self.settings['oauth_client_secret'], self.session())
        code = credentials.get_code()
        if not code.get('device_code'):
            raise ValueError('Google could not start OAuth. Check your client credentials and enable the YouTube Data API.')
        url = code.get('verification_url') or code.get('verification_uri')
        if not url or urlparse(url).scheme != 'https': raise ValueError('Google returned an invalid sign-in address.')
        report(f"Open {url} and enter code {code['user_code']}. Waiting for approval…")
        webbrowser.open(url + '?' + urlencode({'user_code': code['user_code']}))
        interval = max(1, float(code.get('interval', 5)))
        deadline = time.monotonic() + min(1800, float(code.get('expires_in', 600)))
        while time.monotonic() < deadline:
            if cancel.wait(interval): raise InterruptedError('Sign-in cancelled')
            raw = credentials.token_from_code(code['device_code'])
            error = raw.get('error')
            if error == 'authorization_pending': continue
            if error == 'slow_down': interval += 5; continue
            if error:
                raise ValueError({'access_denied': 'Google sign-in was declined.', 'expired_token': 'The sign-in code expired. Try again.'}.get(error, 'Google could not complete sign-in. Check your OAuth credentials and try again.'))
            if not raw.get('access_token') or not raw.get('refresh_token'):
                raise ValueError('Google returned an incomplete sign-in response. Try again.')
            token = RefreshingToken(credentials=credentials, **{k: raw[k] for k in ('access_token','refresh_token','scope','token_type','expires_in')})
            token.update(raw)
            if cancel.is_set(): raise InterruptedError('Sign-in cancelled')
            with self.auth_lock:
                if account_path!=self.account_path or generation!=self.auth_generation:
                    raise InterruptedError('Account changed during sign-in')
                config.write_json(account_path/'auth.json', token.as_dict())
                self._api = None
                self.auth_generation += 1
            return 'Google account connected'
        raise ValueError('The sign-in code expired. Try again.')

    def logout(self):
        with self.auth_lock:
            for name in ('auth.json','cookies.txt','browser.json'):
                (self.account_path/name).unlink(missing_ok=True)
            self._api = None
            self.auth_generation += 1
        return 'Account disconnected'

    def items(self, data):
        return [track(x) for x in data if isinstance(x, dict) and
                not (self.settings['hide_explicit'] and x.get('isExplicit'))]

    def search(self, query, filter=None):
        parsed = urlparse(query)
        if parsed.scheme in ('https','http') and parsed.hostname in ('youtube.com','www.youtube.com','music.youtube.com','youtu.be'):
            params = parse_qs(parsed.query)
            if 'list' in params:
                return self.items(self.call('get_playlist',params['list'][0],limit=None)['tracks'])
            video = parsed.path.strip('/') if parsed.hostname == 'youtu.be' else params.get('v',[''])[0]
            if video:
                return [track(self.call('get_song',video)['videoDetails'])]
        return self.items(self.call('search', query, filter=filter or self.settings['search_filter'], limit=self.settings['search_limit']))

    def browse(self, section):
        methods = {'Liked songs':'get_liked_songs','Library songs':'get_library_songs',
                   'Albums':'get_library_albums','Artists':'get_library_subscriptions',
                   'Playlists':'get_library_playlists','YouTube history':'get_history'}
        if section == 'Home':
            shelves = self.call('get_home', limit=5)
            return self.items([x for shelf in shelves for x in shelf.get('contents',[])])
        if section == 'Charts':
            charts = self.call('get_charts', country=self.settings['country'])
            return self.items([x for value in charts.values() if isinstance(value,dict) for x in value.get('items',[])])
        data = self.call(methods[section])
        if isinstance(data, dict):
            data = data.get('tracks',[])
        return self.items(data)

    def expand(self, item):
        raw = item['raw']
        ident = item['browse_id']
        if item['kind'] == 'artists' or ident.startswith('UC'):
            data = self.call('get_artist',ident)
            return self.items([x for name in ('songs','albums','singles','videos')
                for x in (data.get(name) or {}).get('results',[])])
        if ident.startswith(('MPRE','OLAK')) or item['kind'] == 'albums':
            data = self.call('get_album',ident)
            songs = self.items(data['tracks'])
            for song in songs:
                song['album'] = data.get('title','')
                song['art'] = item['art']
            return songs
        ident = raw.get('playlistId') or ident.removeprefix('VL')
        return self.items(self.call('get_playlist',ident,limit=None)['tracks'])

    def radio(self, item):
        if item.get('browse_id','').startswith('UC'):
            artist = self.call('get_artist',item['browse_id'])
            if not artist.get('radioId'): raise ValueError('This artist has no radio station available')
            return self.items(self.call('get_watch_playlist',playlistId=artist['radioId'],limit=50)['tracks'])
        return self.items(self.call('get_watch_playlist', videoId=item['id'], radio=True, limit=50)['tracks'])

    def related(self,item):
        watch = self.call('get_watch_playlist',videoId=item['id'])
        if not watch.get('related'): return []
        shelves = self.call('get_song_related',watch['related'])
        return self.items([x for shelf in shelves for x in shelf.get('contents',[])])

    def resolve(self,item):
        from .downloads import local_copy
        downloaded=local_copy(self.settings,item)
        if downloaded: return {'url':downloaded['path'],'headers':{}}
        if item.get('path'): return self._resolve(item)
        if self.settings['offline']: raise ValueError('Track is not downloaded. Disable offline mode to stream it.')
        key=(self.settings['account'],self.settings['quality'],item['id'])
        from concurrent.futures import Future
        with self.lock:
            cached=self.streams.get(key)
            if cached and cached[0]>time.monotonic(): return dict(cached[1])
            pending=self.resolving.get(key)
            owner=pending is None
            if owner:
                pending=Future()
                self.resolving[key]=pending
        if not owner: return pending.result(timeout=90)
        try:
            stream=self._resolve(item)
            with self.lock:
                self.streams[key]=(time.monotonic()+600,stream)
                if len(self.streams)>64: self.streams.pop(next(iter(self.streams)))
            pending.set_result(stream)
            return dict(stream)
        except Exception as exc:
            pending.set_exception(exc)
            raise
        finally:
            with self.lock: self.resolving.pop(key,None)

    def forget(self,item):
        if item:
            with self.lock: self.streams.pop((self.settings['account'],self.settings['quality'],item['id']),None)

    def _resolve(self, item):
        if item.get('path'):
            path = Path(item['path'])
            if not path.is_file():
                raise ValueError('Local audio file no longer exists')
            return {'url':str(path), 'headers':{}}
        from yt_dlp import YoutubeDL
        quality = self.settings['quality']
        fmt = {'best':'bestaudio/best', 'balanced':'bestaudio[abr<=160]/bestaudio/best',
               'low':'worstaudio/worst'}[quality]
        options = dict(format=fmt, quiet=True, no_warnings=True, logger=QuietLogger(),
                       noplaylist=True, socket_timeout=self.settings['network_timeout'],
                       retries=self.settings['retries'], extractor_retries=self.settings['retries'], cachedir=False,
                       js_runtimes={'deno':{},'node':{}})
        cookie_path = self.account_path/'cookies.txt'
        # The public music client is usually fastest. Avoid a slow authenticated
        # attempt before every public song; retain it for restricted tracks.
        candidates = [('visionos',False)]
        if cookie_path.exists(): candidates.append((None,True))
        candidates.append((None,False))
        for client,authenticated in candidates:
            attempt = dict(options)
            if client:
                attempt.update(socket_timeout=min(8,self.settings['network_timeout']),extractor_retries=0,retries=0)
                attempt['extractor_args'] = {'youtube':{'player_client':[client]}}
            if authenticated:
                attempt['cookiefile'] = str(cookie_path)
            try:
                with YoutubeDL(attempt) as ydl:
                    info = ydl.extract_info('https://music.youtube.com/watch?v='+item['id'], download=False)
                if not info or not info.get('url'): continue
                headers = info.get('http_headers',{})
                # A resolved URL can still be forbidden by googlevideo. Check the
                # open-ended request mpv uses, rather than accepting metadata alone.
                with requests.get(info['url'],headers=headers | {'Range':'bytes=0-'},stream=True,
                                  timeout=self.settings['network_timeout']) as response:
                    response.raise_for_status()
                return {'url':info['url'], 'headers':headers, 'ext':info.get('ext','webm')}
            except Exception:
                continue
        raise RuntimeError('YouTube did not provide playable audio. Reconnect your account or update yt-dlp.')

    def get_lyrics(self, item):
        if item.get('path'):
            sidecar = Path(item['path']).with_suffix('.lrc')
            if sidecar.exists():
                return lyrics.parse_lrc(sidecar.read_text())
            plain=Path(item['path']).with_suffix('.txt')
            if plain.exists(): return lyrics.Document(plain=plain.read_text())
        digest = hashlib.sha256(f"{item['artist']}|{item['title']}|{item['duration']}".encode()).hexdigest()
        path = config.CACHE/'lyrics'/(digest+'.json')
        record = config.read_json(path, {}) if self.settings['cache'] else {}
        if record:
            return lyrics.from_record(record)
        if self.settings['offline']: return lyrics.Document(plain='No lyrics saved for this track.')
        if self.settings['lyrics_source'] != 'youtube':
            try:
                response = requests.get('https://lrclib.net/api/get',params={
                    'track_name':item['title'],'artist_name':item['artist'],
                    'album_name':item['album'],'duration':round(item['duration'])},
                    headers={'User-Agent':'tmusic/0.1 (https://github.com/JudokaCube/tmusic)'},
                    timeout=self.settings['network_timeout'])
                record = response.json() if response.ok and len(response.content)<=lyrics.MAX_BYTES else {}
                if not record:
                    response=requests.get('https://lrclib.net/api/search',params={
                        'track_name':matching.clean_title(item['title']),
                        'artist_name':matching.primary_artist(item['artist'])},timeout=8)
                    if response.ok and len(response.content)<=lyrics.MAX_BYTES:
                        results=response.json()
                        if isinstance(results,list):
                            record=matching.best_match(results,item['title'],item['artist'],item['duration']) or {}
                if record:
                    if self.settings['cache']:
                        config.write_json(path, record)
                        self.trim_cache()
                    return lyrics.from_record(record)
            except requests.RequestException:
                pass
        if self.settings['lyrics_source'] != 'lrclib' and item['id'] and not item.get('path'):
            data = self.call('get_watch_playlist',videoId=item['id'])
            if data.get('lyrics'):
                result = self.call('get_lyrics',data['lyrics'])
                return lyrics.Document(plain=result.get('lyrics',''))
        return lyrics.Document(plain='No lyrics found for this track.')

    def trim_cache(self):
        files = sorted((p for p in config.CACHE.rglob('*') if p.is_file()), key=lambda p:p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        limit = self.settings['cache_mb']*1024*1024
        for path in files:
            if total <= limit: break
            total -= path.stat().st_size
            path.unlink(missing_ok=True)

    def local_files(self, folder=None):
        from mutagen import File
        result = []
        root = Path(folder or self.settings['local_folder']).expanduser()
        if not root.is_dir():
            raise ValueError('Set an existing music folder in Library & session settings')
        for path in sorted(root.rglob('*')):
            if path.suffix.lower() not in ('.mp3','.flac','.ogg','.opus','.m4a','.wav','.aac','.wma'): continue
            try:
                meta = File(path, easy=True)
                tags = meta or {}
                item = track({'title':tags.get('title',[path.stem])[0],
                    'artists':[{'name':tags.get('artist',['Unknown artist'])[0]}],
                    'album':{'name':tags.get('album',[''])[0]},
                    'duration_seconds':meta.info.length if meta is not None else 0})
                item['art']=path.resolve().as_uri()
                item.update(path=str(path.resolve()), id=hashlib.sha256(str(path).encode()).hexdigest()[:16],kind='songs')
                result.append(item)
            except Exception:
                continue
        return result
