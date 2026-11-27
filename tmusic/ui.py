"""Arrow-key terminal interface with searchable, categorized settings."""
import copy
import curses
import io
import json
from pathlib import Path
import time
import webbrowser

import requests
from . import config, rendering, visualizer, lyrics, diagnostics


def stamp(seconds):
    seconds = max(0,int(seconds))
    return f'{seconds//60}:{seconds%60:02}'

def label(key):
    return key.removeprefix('viz_').removeprefix('key_').replace('_',' ').capitalize()

HELP = {
    'discord_client_id':'Your Discord application ID from discord.com/developers/applications. No bot token needed.',
    'discord':'Share your listening activity with the Discord desktop app. Off by default.',
    'browser':'Browser whose YouTube login will be imported when you choose Connect signed-in browser.',
    'browser_profile':'Optional browser profile name or path. Leave blank to use its default profile.',
    'account':'Named local account slot. Changing this switches the active YouTube account.',
    'oauth_client_id':'Optional Google TV/limited-input OAuth client ID. Browser-session login needs no client ID.',
    'oauth_client_secret':'Optional Google OAuth client secret. Stored in your private settings file.',
    'crossfade':'Seconds of overlap between tracks. Zero uses mpv gapless playback.',
    'viz_backend':'Capture the desktop output through PulseAudio or PipeWire; no microphone capture.',
    'cache':'Keep lyrics and artwork locally to reduce requests.',
    'audio_device':'auto, or an mpv audio-device name. Use Sound → Choose output device.',
    'lastfm_api_key':'Your Last.fm API credentials, then connect in Account & integrations.',
    'listenbrainz':'Store your ListenBrainz token using Account & integrations first.',
    'offset':'Lyric timing adjustment in seconds. Positive values show lyrics earlier.',
    'sleep_minutes':'Pause playback after this many minutes. Saving settings restarts the timer.',
}


class UI:
    SECTIONS = ['Search','Home','Charts','Liked songs','Library songs','Albums','Artists',
                'Playlists','Queue','History','Local music','Lyrics','Settings','Account & integrations','Help']
    def __init__(self, screen, player, integrations):
        self.screen, self.player, self.integrations = screen,player,integrations
        self.settings, self.service = player.settings,player.service
        self.rows = []
        self.index = 0
        self.section = 'Search'
        self.context = None
        self.job = None
        self.notice = ''
        self.visuals = visualizer.Visualizer()
        self.art = None
        self.art_job = None
        self.art_id = None
        self.lastfm_token = None
        self.running = True
        self.screen.keypad(True)
        curses.set_escdelay(25)
        self.screen.timeout(100)
        try: curses.curs_set(0)
        except curses.error: pass
        self.configure()

    def configure(self):
        rendering.configure(self.settings)
        curses.mousemask(curses.ALL_MOUSE_EVENTS if self.settings['mouse'] else 0)
        self.screen.timeout(max(16,int(1000/self.settings['fps'])))

    def put(self,y,text,attr=0,x=2):
        h,w = self.screen.getmaxyx()
        if 0<=y<h-1 and w>x+1:
            try: self.screen.addstr(y,x,rendering.clip_text(str(text),w-x-2),attr)
            except curses.error: pass

    def key(self):
        try: return self.screen.get_wch()
        except curses.error: return None

    def prompt(self,title,initial='',secret=False):
        text = str(initial)
        while self.running:
            rendering.chrome(self.screen,self.settings)
            self.put(2,title,curses.A_BOLD)
            self.put(4,('*'*len(text) if secret else text)+'▏')
            self.put(6,'Enter confirm · Esc cancel · Backspace delete · Ctrl+U clear',curses.A_DIM)
            self.screen.refresh()
            key = self.key()
            if key in ('\n','\r',curses.KEY_ENTER): return text
            if key == '\x1b': return None
            if key in (curses.KEY_BACKSPACE,'\x7f','\b'): text = text[:-1]
            elif key == '\x15': text = ''
            elif isinstance(key,str) and key.isprintable() and len(text)<4096: text += key
        return None

    def menu(self,title,values,index=0,description=None):
        if not values: return None
        index = max(0,min(index,len(values)-1))
        while self.running:
            h,w = self.screen.getmaxyx()
            rendering.chrome(self.screen,self.settings)
            self.put(1,title,curses.A_BOLD)
            height = max(1,h-8)
            start = max(0,min(index-height//2,len(values)-height))
            for row,value in enumerate(values[start:start+height],3):
                selected = start+row-3==index
                self.put(row,('› ' if selected else '  ')+str(value),curses.A_REVERSE if selected else 0)
            if description: self.put(h-4,description(index),curses.A_DIM)
            self.put(h-2,f'↑↓ choose · Enter select · Esc back   {index+1}/{len(values)}',curses.A_DIM)
            self.screen.refresh()
            key = self.key()
            if key == '\x1b': return None
            if key in ('\n','\r',curses.KEY_ENTER): return index
            if key == curses.KEY_UP: index = max(0,index-1)
            elif key == curses.KEY_DOWN: index = min(len(values)-1,index+1)
            elif key == curses.KEY_PPAGE: index = max(0,index-height)
            elif key == curses.KEY_NPAGE: index = min(len(values)-1,index+height)
            elif key == curses.KEY_HOME: index = 0
            elif key == curses.KEY_END: index = len(values)-1
            elif key == curses.KEY_MOUSE:
                try:
                    _,_,y,_,state = curses.getmouse()
                    if state & curses.BUTTON4_PRESSED: index = max(0,index-3)
                    elif state & getattr(curses,'BUTTON5_PRESSED',0): index = min(len(values)-1,index+3)
                    elif state & (curses.BUTTON1_CLICKED|curses.BUTTON1_DOUBLE_CLICKED) and 3<=y<3+height:
                        index = min(len(values)-1,start+y-3)
                        if state & curses.BUTTON1_DOUBLE_CLICKED: return index
                except curses.error: pass

    def confirm(self,title): return self.menu(title,['Cancel','Confirm']) == 1

    def message(self,title,text):
        self.menu(title,[text,'Back'])

    def background(self,fn,callback=None):
        if self.job:
            self.notice = 'Please wait for the current request to finish'
            return
        self.job = (self.player.pool.submit(fn),callback)
        self.notice = 'Loading…'

    def poll(self):
        if self.job and self.job[0].done():
            future,callback = self.job
            self.job = None
            try:
                result = future.result()
                if callback: callback(result)
                if self.job is None and self.notice == 'Loading…':
                    self.notice = result if isinstance(result,str) else 'Done'
            except Exception as exc:
                diagnostics.record('Action failed',exc)
                self.notice = str(exc) if isinstance(exc,ValueError) else 'Request failed. Check your connection or reconnect your account.'
        item = self.player.playing_item
        if self.settings['album_art'] and item and item.get('art') and self.art_id!=item['art']:
            self.art_id = item['art']
            self.art = None
            self.art_job = self.player.pool.submit(self.load_art,item['art'])
        if self.art_job and self.art_job.done():
            try: self.art = self.art_job.result()
            except Exception: self.art = None
            self.art_job = None

    def load_art(self,url):
        from PIL import Image
        import hashlib
        path = config.CACHE/'art'/(hashlib.sha256(url.encode()).hexdigest()+'.jpg')
        if self.settings['cache'] and path.exists(): data = path.read_bytes()
        else:
            with requests.get(url,timeout=self.settings['network_timeout'],stream=True) as response:
                response.raise_for_status()
                data = response.raw.read(5_000_001)
                if len(data)>5_000_000: raise ValueError('Artwork too large')
            if self.settings['cache']:
                path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                path.write_bytes(data)
                self.service.trim_cache()
        image = Image.open(io.BytesIO(data)).convert('RGB').resize((16,8))
        return [[16+36*round(r/255*5)+6*round(g/255*5)+round(b/255*5) for r,g,b in
                 [image.getpixel((x,y)) for x in range(16)]] for y in range(8)]

    def show_rows(self,rows,context=None):
        self.rows = rows
        self.index = 0
        self.context = context

    def search(self):
        query = self.prompt('Search YouTube Music — song, artist, album, playlist or URL')
        if not query: return
        self.section = 'Search'
        options = ['Songs','Videos','Albums','Artists','Playlists','Search suggestions']
        chosen = self.menu('Search for '+query,options,options.index(self.settings['search_filter'].capitalize()))
        if chosen is None: return
        if chosen==5:
            self.background(lambda:self.service.call('get_search_suggestions',query),self.suggestions)
        else: self.background(lambda:self.service.search(query,options[chosen].lower()),self.show_rows)

    def suggestions(self,values):
        values = [v if isinstance(v,str) else v.get('text','') for v in values]
        choice = self.menu('Suggestions',values)
        if choice is not None: self.background(lambda:self.service.search(values[choice]),self.show_rows)

    def navigate(self):
        chosen = self.menu('tmusic',self.SECTIONS,self.SECTIONS.index(self.section) if self.section in self.SECTIONS else 0)
        if chosen is None: return
        self.section = self.SECTIONS[chosen]
        self.context = None
        if self.section=='Search': self.search()
        elif self.section=='Settings': self.settings_menu()
        elif self.section=='Account & integrations': self.accounts()
        elif self.section=='Help': self.help()
        elif self.section=='Queue': self.show_rows(self.player.queue.items)
        elif self.section=='History': self.show_rows(self.player.history)
        elif self.section=='Local music': self.background(self.service.local_files,self.show_rows)
        elif self.section!='Lyrics': self.background(lambda:self.service.browse(self.section),self.show_rows)

    def settings_menu(self):
        draft = copy.deepcopy(self.settings)
        selected = 0
        names = list(config.CATEGORIES)+['Search settings','Appearance preset','Visualizer preset',
            'Choose output device','Export settings','Import settings','Reset defaults','Save changes']
        while True:
            chosen = self.menu('Settings — changes apply when saved',names,selected)
            if chosen is None:
                if draft!=self.settings and not self.confirm('Discard unsaved settings?'): continue
                return
            selected = chosen
            category = names[selected]
            if category=='Save changes':
                try:
                    draft = config.validate(draft)
                    old = dict(self.settings)
                    self.settings.clear()
                    self.settings.update(draft)
                    try:
                        self.player.apply()
                        config.save(self.settings)
                    except Exception:
                        self.settings.clear()
                        self.settings.update(old)
                        self.player.apply()
                        raise
                    diagnostics.configure(self.settings)
                    self.configure()
                    self.notice = 'Settings saved'
                    return
                except Exception as exc: self.message('Could not save settings',str(exc))
            elif category=='Search settings':
                query = self.prompt('Find a setting')
                if query: self.edit_settings(draft,[k for k in config.DEFAULTS if query.lower() in label(k).lower()],category)
            elif category in ('Appearance preset','Visualizer preset'):
                presets = config.APPEARANCE['presets' if category=='Appearance preset' else 'visualizer_presets']
                chosen = self.menu(category,list(presets))
                if chosen is not None: draft.update(presets[list(presets)[chosen]])
            elif category=='Choose output device':
                devices = self.player.engine.command('get_property','audio-device-list') or []
                chosen = self.menu(category,[d['description'] for d in devices])
                if chosen is not None: draft['audio_device'] = devices[chosen]['name']
            elif category=='Export settings':
                path = self.prompt('Export settings to a new JSON file')
                if path:
                    try:
                        config.export(path,draft)
                        self.message('Settings exported',path)
                    except Exception as exc: self.message('Export failed',str(exc))
            elif category=='Import settings':
                path = self.prompt('Import settings from a JSON file')
                if path:
                    try: draft = config.import_settings(path)
                    except Exception as exc: self.message('Import failed',str(exc))
            elif category=='Reset defaults':
                if self.confirm('Reset all settings to defaults?'): draft = copy.deepcopy(config.DEFAULTS)
            else: self.edit_settings(draft,config.CATEGORIES[category],category)

    def edit_settings(self,draft,keys,title):
        index = 0
        while keys:
            def display(k):
                value = draft[k]
                if k in config.SECRETS: value = '••••' if value else 'Not set'
                if isinstance(value,bool): value = 'On' if value else 'Off'
                if value == ' ': value = 'Space'
                return label(k)+'   '+str(value)
            chosen = self.menu(title,[display(k) for k in keys],index,
                lambda i:HELP.get(keys[i],'Enter to change · Esc returns to categories'))
            if chosen is None: return
            index = chosen
            key = keys[index]
            choices = config.CHOICES.get(key)
            if key=='viz_source': choices = visualizer.sources()
            if isinstance(draft[key],bool): draft[key] = not draft[key]
            elif choices:
                value = self.menu(label(key),[str(x) for x in choices],choices.index(draft[key]) if draft[key] in choices else 0)
                if value is not None: draft[key] = choices[value]
            else:
                value = self.prompt(label(key),draft[key],secret=key in config.SECRETS)
                if value is not None:
                    try: draft[key] = type(config.DEFAULTS[key])(value)
                    except ValueError: self.message('Invalid value','Enter a number')

    def accounts(self):
        values = ['Sign in with default browser','Connect signed-in browser','Sign in with Google OAuth',
                  'Switch account','Disconnect current account','Connect ListenBrainz','Connect Last.fm',
                  'Finish Last.fm connection','Discord setup','Settings']
        choice = self.menu('Account & integrations — '+self.settings['account'],values)
        if choice is None: return
        if choice==0: self.notice = self.service.login_browser()
        elif choice==1:
            if self.confirm('Import YouTube cookies from '+self.settings['browser']+' into this account?'):
                self.background(self.service.connect_browser)
        elif choice==2:
            curses.def_prog_mode()
            curses.endwin()
            try: self.service.oauth()
            except Exception as exc: self.notice = str(exc)
            finally:
                curses.reset_prog_mode()
                self.screen.clear()
        elif choice==3:
            accounts = sorted(p.name for p in (config.ROOT/'accounts').glob('*') if p.is_dir())+['New account']
            pick = self.menu('Switch account',accounts)
            if pick is not None:
                name = self.prompt('New account name') if accounts[pick]=='New account' else accounts[pick]
                if name:
                    draft = dict(self.settings,account=name)
                    config.validate(draft)
                    self.settings.update(account=name)
                    config.save(self.settings)
                    self.player.invalidate()
                    self.notice = 'Account: '+name
        elif choice==4:
            if self.confirm('Disconnect '+self.settings['account']+'?'): self.notice = self.service.logout()
        elif choice==5:
            from .integrations import secret
            webbrowser.open('https://listenbrainz.org/profile/')
            token = self.prompt('ListenBrainz user token (saved to your system keyring)',secret=True)
            if token:
                secret('listenbrainz_token',token)
                self.settings['listenbrainz'] = True
                config.save(self.settings)
        elif choice==6:
            def started(token):
                self.lastfm_token = token
                self.notice = 'Authorize in your browser, then choose Finish Last.fm connection'
            self.background(self.integrations.scrobbler.start_lastfm,started)
        elif choice==7:
            if not self.lastfm_token: raise ValueError('Choose Connect Last.fm first')
            self.background(lambda:self.integrations.scrobbler.finish_lastfm(self.lastfm_token))
        elif choice==8:
            webbrowser.open('https://discord.com/developers/applications')
            self.message('Discord setup','Create an application named tmusic, then set its Application ID in Discord activity settings.')
        elif choice==9: self.settings_menu()

    def selected(self):
        return self.rows[self.index] if self.rows and 0<=self.index<len(self.rows) else self.player.playing_item

    def open_selected(self):
        item = self.selected()
        if not item: return
        if self.section=='Queue': self.player.play(self.index)
        elif item.get('id') and (item.get('path') or item['kind'] in ('songs','videos','song','video')):
            playable = [x for x in self.rows[self.index:] if x.get('id') and not x.get('browse_id')]
            self.player.play_items(playable or [item])
        else:
            self.background(lambda:self.service.expand(item),lambda rows:self.show_rows(rows,item))

    def choose_playlist(self,callback):
        def choose(rows):
            index = self.menu('Choose playlist',[r['title'] for r in rows])
            if index is not None: callback(rows[index])
        self.background(lambda:self.service.browse('Playlists'),choose)

    def playlist_id(self,item):
        return item['raw'].get('playlistId') or item['browse_id'].removeprefix('VL')

    def actions(self):
        item = copy.deepcopy(self.selected())
        actions = ['Play / open','Play next','Add to queue','Start radio','Related music','Like','Remove like','Save to library',
            'Remove from library','Follow artist','Unfollow artist','Add to playlist','Create playlist',
            'Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist',
            'Move down in this playlist','Move up in queue','Move down in queue','Remove from queue',
            'Clear queue','Save queue as YouTube playlist','Export queue','Import queue','Retry lyrics',
            'Load lyric file','Translate lyrics','Clear listening history','Clear cache','Shuffle','Repeat',
            'Sleep timer','Account & integrations','Settings','Quit']
        choice = self.menu('Actions'+(' — '+item['title'] if item else ''),actions)
        if choice is None: return
        action = actions[choice]
        if action=='Play / open': self.open_selected()
        elif action in ('Play next','Add to queue'):
            if not item: return
            def add(rows):
                with self.player.lock:
                    self.player.queue.add(rows,next=action=='Play next')
                    self.player.invalidate()
            if item.get('id'): add([item])
            else: self.background(lambda:self.service.expand(item),add)
        elif action=='Start radio' and item: self.background(lambda:self.service.radio(item),self.player.play_items)
        elif action=='Related music' and item: self.background(lambda:self.service.related(item),self.show_rows)
        elif action in ('Like','Remove like') and item:
            self.background(lambda:self.service.call('rate_song',item['id'],'LIKE' if action=='Like' else 'INDIFFERENT'))
        elif action in ('Save to library','Remove from library') and item:
            tokens = item['raw'].get('feedbackTokens') or {}
            token = tokens.get('add' if action=='Save to library' else 'remove')
            if token: self.background(lambda:self.service.call('edit_song_library_status',[token]))
            elif item.get('browse_id'):
                self.background(lambda:self.service.call('rate_playlist',self.playlist_id(item),'LIKE' if action=='Save to library' else 'INDIFFERENT'))
            else: raise ValueError('This result has no library action. Open it from your library or like the song.')
        elif action in ('Follow artist','Unfollow artist') and item:
            artists = item['raw'].get('artists') or []
            ident = item['browse_id'] if item['browse_id'].startswith('UC') else next((a.get('id') for a in artists if a.get('id')),None)
            if not ident: raise ValueError('Open an artist result to follow or unfollow')
            self.background(lambda:self.service.call('subscribe_artists' if action=='Follow artist' else 'unsubscribe_artists',[ident]))
        elif action=='Add to playlist' and item:
            self.choose_playlist(lambda playlist:self.background(lambda:self.service.call('add_playlist_items',self.playlist_id(playlist),[item['id']])))
        elif action in ('Create playlist','Save queue as YouTube playlist'):
            title = self.prompt('Playlist name')
            if title:
                ids = [x['id'] for x in self.player.queue.items if not x.get('path')] if action.startswith('Save') else []
                self.background(lambda:self.service.call('create_playlist',title,'',privacy_status='PRIVATE',video_ids=ids))
        elif action in ('Rename playlist','Delete playlist'):
            def edit(playlist):
                ident = self.playlist_id(playlist)
                if action=='Delete playlist':
                    if self.confirm('Delete playlist '+playlist['title']+'?'): self.background(lambda:self.service.call('delete_playlist',ident))
                else:
                    title = self.prompt('Playlist name',playlist['title'])
                    if title: self.background(lambda:self.service.call('edit_playlist',ident,title=title))
            self.choose_playlist(edit)
        elif action in ('Remove from this playlist','Move up in this playlist','Move down in this playlist'):
            if not self.context or not item or not item['raw'].get('setVideoId'): raise ValueError('Open a playlist first')
            ident = self.playlist_id(self.context)
            if action.startswith('Remove'):
                if self.confirm('Remove '+item['title']+' from this playlist?'):
                    self.background(lambda:self.service.call('remove_playlist_items',ident,[item['raw']]),lambda _:self.rows.pop(self.index))
            else:
                target = self.index-1 if 'up' in action else self.index+2
                if target<0 or target>len(self.rows): return
                move = (item['raw']['setVideoId'],self.rows[target]['raw']['setVideoId']) if target<len(self.rows) else item['raw']['setVideoId']
                self.background(lambda:self.service.call('edit_playlist',ident,moveItem=move),lambda _:self.background(lambda:self.service.expand(self.context),lambda rows:self.show_rows(rows,self.context)))
        elif action in ('Move up in queue','Move down in queue','Remove from queue'):
            if self.section!='Queue': raise ValueError('Open the queue first')
            with self.player.lock:
                self.player.invalidate()
                if action=='Remove from queue':
                    if self.index==self.player.queue.index: self.player.stop()
                    self.player.queue.remove(self.index)
                else:
                    target = self.index+(-1 if 'up' in action else 1)
                    self.player.queue.move(self.index,target)
                    self.index = max(0,min(len(self.rows)-1,target))
        elif action=='Clear queue':
            if self.confirm('Clear the queue and stop playback?'):
                self.player.stop()
                with self.player.lock:
                    self.player.queue.items.clear()
                    self.player.queue.index = -1
        elif action=='Export queue':
            path = self.prompt('Export queue to a new JSON file')
            if path:
                if Path(path).expanduser().exists(): raise ValueError('Choose a new file')
                config.write_json(Path(path).expanduser(),self.player.queue.items)
        elif action=='Import queue':
            path = self.prompt('Import queue JSON file')
            if path:
                from .runtime import validate_queue
                data = validate_queue(json.loads(Path(path).expanduser().read_text()))
                with self.player.lock: self.player.queue.add(data)
        elif action=='Retry lyrics' and self.player.playing_item:
            self.background(lambda:self.service.get_lyrics(self.player.playing_item),lambda doc:setattr(self.player,'document',doc))
        elif action=='Load lyric file':
            path = self.prompt('LRC or Lyricsfile path')
            if path:
                data = Path(path).expanduser().read_text()
                self.player.document = lyrics.parse_lrc(data) if path.endswith('.lrc') else lyrics.parse_lyricsfile(data)
        elif action=='Translate lyrics':
            text = self.player.document.plain or '\n'.join(x.text for x in self.player.document.lines)
            if text and self.confirm('Send these lyrics to Google Translate in your browser?'):
                from urllib.parse import urlencode
                webbrowser.open('https://translate.google.com/?'+urlencode({'sl':'auto','tl':self.settings['language'],'text':text[:5000],'op':'translate'}))
        elif action=='Clear listening history':
            if self.confirm('Clear local listening history?'):
                self.player.history.clear()
                self.player.save()
        elif action=='Clear cache':
            if self.confirm('Clear cached lyrics and artwork?'):
                for folder in ('lyrics','art'):
                    for path in (config.CACHE/folder).glob('*'):
                        if path.is_file(): path.unlink()
        elif action=='Shuffle':
            self.settings['shuffle'] = not self.settings['shuffle']
            self.player.invalidate()
        elif action=='Repeat':
            pick = self.menu('Repeat',['Off','All','One'])
            if pick is not None:
                self.settings['repeat'] = ['off','all','one'][pick]
                self.player.invalidate()
        elif action=='Sleep timer':
            values = config.CHOICES['sleep_minutes']
            pick = self.menu('Sleep timer',['Off' if x==0 else f'{x} minutes' for x in values])
            if pick is not None:
                self.settings['sleep_minutes'] = values[pick]
                self.player.apply_sleep()
        elif action=='Account & integrations': self.accounts()
        elif action=='Settings': self.settings_menu()
        elif action=='Quit': self.running = False

    def help(self):
        self.menu('Controls',[
            'Tab / Esc: navigation menu', '↑↓: select · Enter: play or open',
            'Page Up / Page Down · Home / End: move through lists',
            '← →: seek · + / -: volume',
            'Space: play / pause · > next · < previous',
            '/ search · a actions · s settings · q queue · l lyrics · v visualizer',
            'F1: help · F2: settings · F3: search · F4: actions · F10: quit',
            'Mouse: click selects, double-click plays, wheel scrolls',
            'Shortcuts can be changed in Settings → Controls',
            'Discord: '+(self.integrations.discord.message or 'Disabled'),
            'Back'])

    def draw(self):
        h,w = self.screen.getmaxyx()
        rendering.chrome(self.screen,self.settings)
        if h<12 or w<38:
            self.put(1,'tmusic — enlarge terminal to 38 × 12')
            self.put(3,'F10 quit · playback continues')
            self.screen.refresh()
            return
        self.visuals.configure(self.settings if h>=18 else dict(self.settings,visualizer=False))
        top = 6 if self.settings['compact'] else 8
        top,bottom,panel = visualizer.region(h,self.settings,top=top)
        accent = curses.color_pair(1) if curses.has_colors() else curses.A_BOLD
        title_attr={'bold':curses.A_BOLD,'accent':accent|curses.A_BOLD,'plain':0}[self.settings['title_style']]
        if self.settings['show_header']: self.put(1,'tmusic   / '+self.section,title_attr)
        state = self.player.status()
        item = state['track']
        self.put(2,('♫ '+item['title']+'  —  '+item['artist']) if item else 'Your music, in the terminal',curses.A_BOLD)
        if self.settings['show_status']:
            self.put(3,f"{state['status']}  {stamp(state['position'])} / {stamp(state['duration'])}   Volume {state['volume']}%   Repeat {self.settings['repeat']}"+('   Shuffle' if self.settings['shuffle'] else ''))
        if self.settings['progress']:
            self.put(4,rendering.progress_bar(state['position']/max(1,state['duration']),max(1,w-5),self.settings['progress_style']),accent)
        if self.section=='Lyrics':
            if self.player.document.lines:
                rendering.draw(self.screen,self.player.document,self.player.position+self.settings['offset'],self.settings,top,bottom)
            else:
                for i,line in enumerate(self.player.document.plain.splitlines()[self.index:self.index+max(1,bottom-top)]): self.put(top+i,line)
        else:
            if self.section=='Queue': self.rows = self.player.queue.items
            if self.section=='History': self.rows = self.player.history
            self.index = max(0,min(self.index,len(self.rows)-1))
            available = max(1,bottom-top)
            start = max(0,min(self.index-available//2,len(self.rows)-available))
            if not self.rows:
                self.put(top+1,'Press / to search for music',accent)
                self.put(top+3,'Tab opens your library, queue, settings and account menu.',curses.A_DIM)
                self.put(top+4,'Use the arrow keys and Enter. Press a for track actions.',curses.A_DIM)
            for row,item in enumerate(self.rows[start:start+available],top):
                index = start+row-top
                marker = '▶' if self.section=='Queue' and index==self.player.queue.index else '›' if index==self.index else ' '
                text = f"{marker} {index+1:>3}  {item['title']}  ·  {item['artist']}"
                if item.get('duration'): text += '  '+stamp(item['duration'])
                if item.get('explicit'): text += '  [E]'
                self.put(row,text,curses.A_REVERSE if index==self.index else 0)
        if self.art and self.settings['album_art'] and w>=110 and self.section=='Lyrics' and curses.COLORS>=256 and curses.COLOR_PAIRS>=356:
            for y,row in enumerate(self.art):
                if top+y>=bottom: break
                for x,color in enumerate(row):
                    curses.init_pair(100+color,color,color)
                    try: self.screen.addstr(top+y,w-20+x,' ',curses.color_pair(100+color))
                    except curses.error: pass
        visualizer.draw(self.screen,self.visuals,self.settings,panel)
        self.put(h-3,self.notice or self.player.message,curses.A_DIM)
        if self.settings['show_hints']: self.put(h-2,'Tab menu  / search  Space pause  a actions  s settings  F10 quit',accent)
        self.screen.refresh()

    def run(self):
        try:
            while self.running:
                self.poll()
                self.draw()
                key = self.key()
                try:
                    if key in (curses.KEY_F10,'\x03'):
                        if not self.settings['confirm_quit'] or self.confirm('Quit tmusic?'): self.running=False
                    elif key in ('\t','\x1b'): self.navigate()
                    elif key in (curses.KEY_F1,'?'): self.help()
                    elif key in (curses.KEY_F2,self.settings['key_settings']): self.settings_menu()
                    elif key in (curses.KEY_F3,self.settings['key_search']): self.search()
                    elif key in (curses.KEY_F4,self.settings['key_actions']): self.actions()
                    elif key==self.settings['key_play_pause']: self.player.pause()
                    elif key==self.settings['key_next']: self.player.next()
                    elif key==self.settings['key_previous']: self.player.previous()
                    elif key==self.settings['key_queue']:
                        self.section='Queue'
                        self.show_rows(self.player.queue.items)
                    elif key==self.settings['key_lyrics']:
                        self.section='Lyrics'
                        self.index=0
                    elif key==self.settings['key_visualizer']:
                        self.settings['visualizer']=not self.settings['visualizer']
                        config.save(self.settings)
                    elif key in ('\n','\r',curses.KEY_ENTER): self.open_selected()
                    elif key==curses.KEY_UP: self.index=max(0,self.index-1)
                    elif key==curses.KEY_DOWN: self.index+=1
                    elif key==curses.KEY_PPAGE: self.index=max(0,self.index-10)
                    elif key==curses.KEY_NPAGE: self.index+=10
                    elif key==curses.KEY_HOME: self.index=0
                    elif key==curses.KEY_END: self.index=max(0,len(self.rows)-1)
                    elif key==curses.KEY_LEFT: self.player.seek(-self.settings['seek_step'])
                    elif key==curses.KEY_RIGHT: self.player.seek(self.settings['seek_step'])
                    elif key in ('+','='): self.player.volume(self.settings['volume']+5)
                    elif key=='-': self.player.volume(self.settings['volume']-5)
                    elif key==curses.KEY_MOUSE:
                        _,_,y,_,state=curses.getmouse()
                        if state & curses.BUTTON4_PRESSED: self.index=max(0,self.index-3)
                        elif state & getattr(curses,'BUTTON5_PRESSED',0): self.index+=3
                        else:
                            top,bottom,_=visualizer.region(self.screen.getmaxyx()[0],self.settings,top=6 if self.settings['compact'] else 8)
                            start=max(0,min(self.index-(bottom-top)//2,len(self.rows)-(bottom-top)))
                            if top<=y<bottom:
                                self.index=max(0,min(len(self.rows)-1,start+y-top))
                                if state & curses.BUTTON1_DOUBLE_CLICKED: self.open_selected()
                except Exception as exc:
                    diagnostics.record('UI action failed',exc)
                    self.notice = str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Could not finish that action'
        finally:
            self.visuals.close()


def run(player,integrations):
    curses.wrapper(lambda screen:UI(screen,player,integrations).run())
