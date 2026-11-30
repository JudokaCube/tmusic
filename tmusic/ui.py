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
                'Playlists','Queue','Downloads','History','Local music','Lyrics','Settings','Account & integrations','Help']
    def __init__(self, screen, player, integrations):
        self.screen, self.player, self.integrations = screen,player,integrations
        self.settings, self.service = player.settings,player.service
        self.rows = []
        self.marked=set()
        self.hits=[]
        self.last_click=0
        self.list_start=0
        self.content_bounds=(0,0,0,0)
        from .artwork import Painter
        self.painter=Painter()
        self.warm_job=None
        self.warm_id=None
        self.warm_at=0
        self.back_stack=[]
        self.focus='songs'
        self.nav_index=0
        self.last_query=''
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
        curses.set_escdelay(10)
        curses.mouseinterval(0)
        self.screen.timeout(100)
        try: curses.curs_set(0)
        except curses.error: pass
        self.configure()

    def configure(self):
        rendering.configure(self.settings)
        curses.mousemask(curses.BUTTON1_PRESSED|curses.BUTTON4_PRESSED|getattr(curses,'BUTTON5_PRESSED',0) if self.settings['mouse'] else 0)
        self.screen.timeout(max(16,int(1000/self.settings['fps'])))

    def put(self,y,text,attr=0,x=2):
        h,w = self.screen.getmaxyx()
        if 0<=y<h-1 and w>x+1:
            try: self.screen.addstr(y,x,rendering.clip_text(str(text),w-x-2),attr)
            except curses.error: pass

    def key(self):
        try:
            key=self.screen.get_wch()
            if key in ('\x03',curses.KEY_F10): self.running=False
            return key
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

    def confirm(self,title): return self.menu(title,['Cancel','Confirm']) == 1

    def message(self,title,text):
        import textwrap
        while self.running:
            self.draw(present=False)
            h,w=self.screen.getmaxyx()
            width=max(16,min(76,w-4))
            lines=textwrap.wrap(str(text),max(10,width-6))
            height=min(h-2,len(lines)+5)
            y=max(0,(h-height)//2);x=max(0,(w-width)//2)
            self.frame(y,x,height,width,title)
            for row,line in enumerate(lines[:max(1,height-4)],y+2): self.put(row,line,0,x+3)
            self.put(y+height-2,'Enter / Esc close',curses.A_DIM,x+3)
            self.screen.refresh()
            if self.key() in ('\n','\r','\x1b',curses.KEY_ENTER): return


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
        item = self.player.playing_item or self.selected()
        selected=self.selected()
        if selected and selected.get('kind') in ('songs','videos') and selected.get('id') and not self.settings['offline']:
            if selected['id']!=self.warm_id:
                self.warm_id=selected['id']; self.warm_at=time.monotonic()
            elif time.monotonic()-self.warm_at>.15 and (self.warm_job is None or self.warm_job.done()):
                self.warm_at=float('inf')
                self.warm_job=self.player.pool.submit(self.service.resolve,copy.deepcopy(selected))
        if self.settings['album_art'] and item and item.get('art') and self.art_id!=item['art']:
            self.art_id = item['art']
            self.art = None
            self.art_job = self.player.pool.submit(self.load_art,item['art'])
        if not item or not item.get('art'):
            self.art=None
            self.art_id=None
            self.art_job=None
        if self.art_job and self.art_job.done():
            try: self.art = self.art_job.result()
            except Exception: self.art = None
            self.art_job = None

    def load_art(self,url):
        from .artwork import load
        return load(url,self.settings)

    def show_rows(self,rows,context=None):
        self.rows = rows
        self.marked.clear()
        self.index = 0
        self.context = context

    def search(self):
        query = self.prompt('Search YouTube Music — song, artist, album, playlist or URL')
        if not query: return
        self.remember_view()
        self.last_query=query
        self.section = 'Search'
        if self.job: self.job[0].cancel(); self.job=None
        self.background(lambda:self.service.search(query),self.show_rows)

    def suggestions(self,values):
        values = [v if isinstance(v,str) else v.get('text','') for v in values]
        choice = self.menu('Suggestions',values)
        if choice is not None: self.background(lambda:self.service.search(values[choice]),self.show_rows)

    def accounts(self):
        values = ['Sign in with default browser','Connect signed-in browser','Sign in with Google OAuth',
                  'Switch account','Disconnect current account','Connect ListenBrainz','Connect Last.fm',
                  'Finish Last.fm connection','Discord activity / connection test','Settings']
        choice = self.menu('Account & integrations — '+self.settings['account'],values)
        if choice is None: return
        if choice==0: self.sign_in()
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
        elif choice==8: self.discord_menu()
        elif choice==9: self.settings_menu()

    def discord_menu(self):
        while self.running:
            self.draw(present=False)
            h,w=self.screen.getmaxyx()
            y=max(0,h//2-6)
            self.frame(y,2,12,w-4,'Discord activity')
            self.put(y+2,'Sharing: '+('ON' if self.settings['discord'] else 'OFF'),curses.A_BOLD,4)
            self.put(y+3,self.integrations.discord.message,0,4)
            self.put(y+5,'e enable/disable · t send a 30-second test · Esc back',0,4)
            self.put(y+7,'Check your full Discord profile, not the account menu.',curses.A_DIM,4)
            self.put(y+8,'Discord: Settings → Activity Privacy → share activity.',curses.A_DIM,4)
            self.put(y+9,'Vesktop: enable arRPC. Custom text is in tmusic Settings.',curses.A_DIM,4)
            self.screen.refresh()
            key=self.key()
            if key=='\x1b': return
            if key=='e': self.apply_settings({'discord':not self.settings['discord']})
            if key=='t':
                self.apply_settings({'discord':True})
                self.integrations.discord.preview()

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
            self.remember_view()
            self.background(lambda:self.service.expand(item),lambda rows:self.show_rows(rows,item))

    def enqueue_selected(self):
        item=self.selected()
        if not item: return
        def add(items):
            with self.player.lock: self.player.queue.add(items)
            self.notice=f'{len(items)} song(s) added to queue'
        if item.get('id'): add([item])
        else: self.background(lambda:self.service.expand(item),add)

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
            'Sleep timer','Search filter','Downloads','Account & integrations','Settings','Quit']
        if not self.service.connected():
            actions=[a for a in actions if a not in ('Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist','Add to playlist','Create playlist','Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist','Move down in this playlist','Save queue as YouTube playlist')]
        if self.section!='Queue': actions=[a for a in actions if a not in ('Move up in queue','Move down in queue','Remove from queue')]
        if not self.context: actions=[a for a in actions if 'this playlist' not in a]
        if not item: actions=[a for a in actions if a not in ('Play / open','Play next','Add to queue','Start radio','Related music','Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist','Add to playlist','Rename playlist','Delete playlist')]
        if item and item.get('kind') not in ('artists','artist'): actions=[a for a in actions if a not in ('Follow artist','Unfollow artist')]
        if not self.context and (not item or item.get('kind') not in ('playlist','playlists')): actions=[a for a in actions if a not in ('Rename playlist','Delete playlist')]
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
        elif action=='Downloads': self.download_menu()
        elif action=='Search filter':
            values=config.CHOICES['search_filter']
            pick=self.menu('Search filter',values)
            if pick is not None: self.apply_settings({'search_filter':values[pick]})
        elif action=='Quit': self.running = False

    def help(self):
        self.menu('Controls',[
            'Tab: sidebar/songs · Ctrl+K: all pages · Esc: back · q: quit', '↑↓: select · Enter: play or open',
            'Page Up / Page Down · Home / End: move through lists',
            '← →: seek · + / -: volume',
            'Space: play / pause · > next · < previous',
            '/ search · a actions · s settings · e queue · l lyrics · v visualizer',
            'F1: help · F2: settings · F3: search · F4: actions · q / F10: quit',
            'Mouse: click selects, double-click plays, wheel scrolls',
            'Shortcuts can be changed in Settings → Controls',
            'Discord: '+(self.integrations.discord.message or 'Disabled'),
            'Back'])

    def frame(self,y,x,height,width,title=''):
        if min(height,width)<3: return
        attr=curses.color_pair(1) if curses.has_colors() else curses.A_DIM
        self.put(y,'╭'+'─'*(width-2)+'╮',attr,x)
        for row in range(y+1,y+height-1):
            self.put(row,'│'+' '*(width-2)+'│',attr,x)
        self.put(y+height-1,'╰'+'─'*(width-2)+'╯',attr,x)
        if title: self.put(y,' '+title+' ',curses.A_BOLD,x+2)

    def menu(self,title,values,index=0,description=None):
        if not values: return None
        query=''
        index=max(0,min(index or 0,len(values)-1))
        while self.running:
            h,w=self.screen.getmaxyx()
            choices=[i for i,value in enumerate(values) if query.casefold() in str(value).casefold()]
            if index not in choices: index=choices[0] if choices else -1
            self.draw(present=False)
            width=max(20,min(90,w-4)); height=max(7,min(h-4,len(choices)+7))
            x=max(0,(w-width)//2); y=max(0,(h-height)//2)
            self.frame(y,x,height,width,title[:width-6])
            self.put(y+1,'⌕ '+(query or 'Type to filter…'),curses.A_DIM,x+2)
            count=max(1,height-5)
            offset=choices.index(index) if index in choices else 0
            start=max(0,min(offset-count//2,len(choices)-count))
            visible=choices[start:start+count]
            for row,entry in enumerate(visible,y+2):
                text=('› ' if entry==index else '  ')+str(values[entry])
                self.put(row,rendering.clip_text(text,width-4),curses.A_REVERSE if entry==index else 0,x+2)
            if not choices: self.put(y+2,'No matches',curses.A_DIM,x+2)
            hint=description(index) if description and index>=0 else 'Click or type to find · ↑↓ choose · Enter select · Esc close'
            self.put(y+height-2,rendering.clip_text(hint,width-4),curses.A_DIM,x+2)
            self.screen.refresh()
            key=self.key()
            if key=='\x1b': return None
            if key in ('\n','\r',curses.KEY_ENTER): return index if index>=0 else None
            if key in (curses.KEY_BACKSPACE,'\x7f','\b'): query=query[:-1]
            elif key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
                delta={curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-count,curses.KEY_NPAGE:count}[key]
                if choices: index=choices[max(0,min(len(choices)-1,offset+delta))]
            elif key==curses.KEY_HOME and choices: index=choices[0]
            elif key==curses.KEY_END and choices: index=choices[-1]
            elif key==curses.KEY_MOUSE:
                try:
                    _,mx,my,_,state=curses.getmouse()
                    if x<=mx<x+width and y+2<=my<y+2+len(visible):
                        index=visible[my-y-2]
                        if state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED): return index
                except curses.error: pass
            elif isinstance(key,str) and key.isprintable(): query+=key
        return None

    def settings_menu(self):
        categories=list(config.CATEGORIES)
        category=0; index=0; focus=0; query=''
        while self.running:
            h,w=self.screen.getmaxyx()
            rendering.chrome(self.screen,self.settings)
            self.put(1,'SETTINGS',curses.A_BOLD)
            self.put(2,'Changes save immediately  ·  / find a setting  ·  Tab switch panel  ·  Esc back',curses.A_DIM)
            if h<12 or w<60:
                self.put(4,'Enlarge the terminal to edit settings.')
                self.screen.refresh()
                if self.key()=='\x1b': return
                continue
            keys=[k for k in config.DEFAULTS if query.lower() in label(k).lower()] if query else config.CATEGORIES[categories[category]]
            index=max(0,min(index,len(keys)-1))
            height=h-8
            cat_start=max(0,min(category-height//2,len(categories)-height))
            start=max(0,min(index-height//2,len(keys)-height))
            self.put(4,'CATEGORY',curses.A_DIM)
            self.put(4,('Search: '+query) if query else categories[category],curses.A_BOLD,27)
            for row,cat in enumerate(categories[cat_start:cat_start+height],5):
                active=cat==categories[category] and not query
                self.put(row,rendering.clip_text(('› ' if active else '  ')+cat,23),curses.A_REVERSE if active else curses.A_DIM)
            for row,key in enumerate(keys[start:start+height],5):
                value=self.settings[key]
                if key in config.SECRETS: value='••••' if value else 'Not set'
                elif isinstance(value,bool): value='● On' if value else '○ Off'
                elif value==' ': value='Space'
                elif value=='': value='Not set'
                text=label(key).ljust(25)+'  '+str(value)
                self.put(row,text,curses.A_REVERSE if row-5+start==index and focus else 0,27)
            if keys: self.put(h-3,HELP.get(keys[index],'← / → change value · Enter edit · Esc back'),curses.A_DIM,27)
            self.put(h-2,self.integrations.discord.message if categories[category]=='Discord activity' else 'p presets  ·  b backup / restore  ·  o choose audio output',curses.A_DIM)
            self.screen.refresh()
            key=self.key()
            if key=='\x1b': return
            if key=='\t': focus=1-focus
            elif key=='/':
                query=self.prompt('Find a setting (empty shows categories)') or ''
                index=0; focus=1
            elif key in (curses.KEY_UP,curses.KEY_DOWN):
                delta=-1 if key==curses.KEY_UP else 1
                if focus: index=max(0,min(len(keys)-1,index+delta))
                else: category=max(0,min(len(categories)-1,category+delta)); index=0; query=''
            elif key=='p':
                presets=config.APPEARANCE['presets']|config.APPEARANCE['visualizer_presets']
                pick=self.menu('Apply preset',list(presets))
                if pick is not None: self.apply_settings(presets[list(presets)[pick]])
            elif key=='b':
                pick=self.menu('Settings backup',['Export settings','Import settings','Reset defaults'])
                if pick==0:
                    path=self.prompt('Export to a new JSON file')
                    if path: config.export(path,self.settings)
                elif pick==1:
                    path=self.prompt('Import JSON settings')
                    if path: self.apply_settings(config.import_settings(path))
                elif pick==2 and self.confirm('Reset settings?'): self.apply_settings(config.DEFAULTS)
            elif key=='o':
                devices=self.player.engine.command('get_property','audio-device-list') or []
                pick=self.menu('Audio output',[d['description'] for d in devices])
                if pick is not None: self.apply_settings({'audio_device':devices[pick]['name']})
            elif key==curses.KEY_MOUSE:
                try:
                    _,mx,my,_,state=curses.getmouse()
                    if state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED) and 5<=my<5+height:
                        if mx<25:
                            category=min(len(categories)-1,cat_start+my-5); index=0; focus=1; query=''
                        elif my-5+start<len(keys):
                            index=my-5+start; focus=1
                            self.edit_value(keys[index],1)
                except curses.error: pass
            elif key in ('\n','\r',curses.KEY_ENTER,curses.KEY_LEFT,curses.KEY_RIGHT):
                if not focus: focus=1
                elif keys: self.edit_value(keys[index],-1 if key==curses.KEY_LEFT else 1)

    def apply_settings(self,changes):
        old=dict(self.settings)
        draft=config.validate(old|changes)
        self.settings.update(draft)
        try:
            sound={'volume','speed','normalize','audio_device','bass','mid','treble'}
            if sound.intersection(changes): self.player.engine.apply(self.settings)
            if {'repeat','shuffle','crossfade','quality'}.intersection(changes): self.player.invalidate()
            if 'sleep_minutes' in changes: self.player.apply_sleep()
            config.save(self.settings)
            self.configure()
        except Exception:
            self.settings.clear(); self.settings.update(old)
            raise

    def edit_value(self,key,delta):
        try:
            value=self.settings[key]
            choices=config.CHOICES.get(key)
            if key=='viz_source': choices=visualizer.sources()
            if isinstance(value,bool): value=not value
            elif choices:
                current=choices.index(value) if value in choices else 0
                value=choices[(current+delta)%len(choices)]
            else:
                answer=self.prompt(label(key),value,secret=key in config.SECRETS)
                if answer is None: return
                value=type(config.DEFAULTS[key])(answer)
            self.apply_settings({key:value})
        except Exception as exc: self.message('Could not change setting',str(exc))

    QUICK_SECTIONS=['Search','Home','Liked songs','Playlists','Queue','Downloads','Local music','History','Lyrics']

    def remember_view(self):
        self.back_stack.append((self.section,list(self.rows),self.index,self.context))
        self.back_stack=self.back_stack[-40:]

    def go_back(self):
        if self.job:
            self.job[0].cancel(); self.job=None
        if self.back_stack:
            self.section,self.rows,self.index,self.context=self.back_stack.pop()
            self.marked.clear()
        self.focus='songs'

    def change_filter(self):
        choices=config.CHOICES['search_filter']
        pick=self.menu('Search for',choices,choices.index(self.settings['search_filter']))
        if pick is not None:
            self.apply_settings({'search_filter':choices[pick]})
            if self.last_query:
                if self.job: self.job[0].cancel(); self.job=None
                self.section='Search'
                self.background(lambda:self.service.search(self.last_query),self.show_rows)

    def goto(self,section):
        if section in ('Settings','Account & integrations','Help'):
            return {'Settings':self.settings_menu,'Account & integrations':self.accounts,'Help':self.help}[section]()
        if section=='Search':
            self.search(); return
        self.remember_view()
        if self.job:
            self.job[0].cancel()
            self.job=None
        self.focus='songs'
        self.rows=[]
        self.section=section
        self.context=None
        self.index=0
        self.marked.clear()
        if section=='Queue': self.show_rows(self.player.queue.items)
        elif section=='History': self.show_rows(self.player.history)
        elif section=='Local music': self.background(self.service.local_files,self.show_rows)
        elif section=='Downloads':
            from .downloads import library
            self.show_rows(library(self.settings))
        elif section!='Lyrics': self.background(lambda:self.service.browse(section),self.show_rows)

    def navigate(self):
        pick=self.menu('Go to',self.SECTIONS)
        if pick is not None: self.goto(self.SECTIONS[pick])

    def download_menu(self):
        item=self.selected()
        manager=self.player.downloads
        options=[]
        if item and item.get('id') and not item.get('path'):
            options.append(('Save song: '+item['title'],lambda:self.queue_downloads([item])))
        marked=[self.rows[i] for i in sorted(self.marked) if i<len(self.rows)]
        if marked: options.append((f'Save {len(marked)} selected songs',lambda:self.queue_downloads(marked)))
        collection=self.context or (item if item and not item.get('id') else None)
        if collection:
            options.append(('Save entire collection: '+collection['title'],
                lambda:self.background(lambda:self.service.expand(collection),self.queue_downloads)))
        songs=[row for row in self.rows if row.get('id') and row.get('kind') in ('songs','song','videos','video') and not row.get('path')]
        if len(songs)>1: options.append((f'Save all {len(songs)} songs shown',lambda:self.queue_downloads(songs)))
        options.extend([('View download progress',self.download_progress),('Open saved music',lambda:self.goto('Downloads'))])
        if any(job['state'] in ('Queued','Downloading') for job in manager.snapshot()):
            options.append(('Cancel pending downloads',manager.cancel))
        pick=self.menu('Offline downloads',[label for label,_ in options])
        if pick is not None: options[pick][1]()

    def queue_downloads(self,items):
        self.notice=self.player.downloads.add(items)
        self.download_progress()

    def download_progress(self):
        manager=self.player.downloads
        while self.running:
            jobs=manager.snapshot()
            rendering.chrome(self.screen,self.settings)
            self.put(1,'DOWNLOADS',curses.A_BOLD)
            self.put(2,'Downloads continue while you browse or play music.',curses.A_DIM)
            if not jobs: self.put(4,'Select a song and press d to save it. Use x to select several.')
            for row,job in enumerate(jobs[-max(1,self.screen.getmaxyx()[0]-8):],4):
                progress=f" {min(1,job['bytes']/job['total']):.0%}" if job['total'] else f" {job['bytes']//1024} KB"
                self.put(row,job['title']+'  ·  '+job['state']+progress)
            self.put(self.screen.getmaxyx()[0]-2,'Esc back · o open saved music · c cancel pending downloads',curses.A_DIM)
            self.screen.refresh()
            key=self.key()
            if key=='\x1b': return
            if key=='c': manager.cancel()
            if key=='o': self.goto('Downloads'); return

    def sign_in(self):
        import threading
        cancelled=threading.Event()
        progress=['Opening your default browser…']
        future=self.player.pool.submit(self.service.login_browser,cancelled,lambda text:progress.__setitem__(0,text))
        try:
            while not future.done() and self.running:
                self.draw(present=False)
                h,w=self.screen.getmaxyx()
                self.frame(max(0,h//2-4),2,8,w-4,'Google sign-in')
                self.put(h//2-2,'Finish signing in to Google in your browser.')
                self.put(h//2,progress[0])
                self.put(h//2+2,'Esc cancel — no copied headers, passwords or client IDs',curses.A_DIM)
                self.screen.refresh()
                if self.key()=='\x1b':
                    cancelled.set()
                    self.notice='Sign-in cancelled'
                    return
            self.notice=future.result()
            self.goto('Playlists')
        except Exception as exc:
            self.notice=str(exc) if isinstance(exc,ValueError) else 'Could not sign in; try again from Account'
            self.message('Google sign-in failed',self.notice)
        finally:
            if not future.done(): cancelled.set()

    def draw(self,present=True):
        h,w=self.screen.getmaxyx()
        rendering.chrome(self.screen,self.settings)
        self.hits=[]
        if h<14 or w<50:
            self.put(1,'tmusic — enlarge terminal to 50 × 14')
            self.put(3,'q quit · Space pause · +/- volume')
            if present: self.screen.refresh()
            return
        accent=curses.color_pair(1) if curses.has_colors() else curses.A_BOLD
        mode=self.settings['app_layout']
        compact=mode=='compact' or w<86
        sidebar=0 if compact or mode=='cinema' else 23
        left=sidebar+2
        right=w-3
        bottom=h-8
        self.put(1,'♫  tmusic',accent|curses.A_BOLD)
        connected=self.service.connected()
        if w>=86:
            self.button(1,17,'[ / Search ]',self.search)
            self.button(1,w-43,'[ s Settings ]',self.settings_menu)
            self.button(1,w-28,'[ i Account ]' if connected else '[ i Sign in with Google ]',self.accounts if connected else self.sign_in)
        else:
            self.button(1,16,'[ / Search ]',self.search)
            self.button(1,w-19,'[ s ]',self.settings_menu)
            self.button(1,w-13,'[ i Login ]' if not connected else '[ i Account ]',self.accounts if connected else self.sign_in)
        self.put(2,'─'*(w-4),curses.A_DIM)
        if sidebar:
            sections=self.QUICK_SECTIONS
            self.put(3,'YOUR MUSIC',curses.A_DIM)
            capacity=max(1,bottom-7)
            active=self.nav_index if self.focus=='navigation' else (sections.index(self.section) if self.section in sections else 0)
            first=max(0,min(active-capacity+1,len(sections)-capacity))
            for row,section in enumerate(sections[first:first+capacity],5):
                number=first+row-5
                self.button(row,2,str(number+1)+' '+section,
                    lambda s=section:self.goto(s),curses.A_REVERSE if (self.focus=='navigation' and number==self.nav_index) or (self.focus!='navigation' and self.section==section) else 0)
            if bottom>17:
                self.button(bottom-1,2,'More pages…',self.navigate)
            for y in range(3,bottom): self.put(y,'│',curses.A_DIM,sidebar)
        heading=self.context['title'] if self.context else self.section.upper()
        self.put(3,rendering.clip_text(heading,max(8,w-left-30)),curses.A_BOLD,left)
        if self.rows and self.section!='Lyrics' and mode!='cinema':
            self.button(3,w-14,'More · a',self.actions)
            self.button(4,left,'▶ Play',self.open_selected)
            self.button(4,left+12,'+ Queue',self.enqueue_selected)
            if w-left>=40: self.button(4,left+25,'↓ Download',self.download_menu)
        if self.section=='Search' and not self.context and w-left>50:
            self.button(3,left+12,self.settings['search_filter'].title()+' ▾',self.change_filter,curses.A_DIM)
        state=self.player.status(); item=state['track']
        art_panel=mode in ('cinema','split') or (mode=='library' and w>=100)
        text_right=right
        if art_panel:
            art_width=min(40,max(18,(w-sidebar)//3))
            art_height=min((art_width+1)//2,max(2,bottom-12))
            art_width=min(art_width,art_height*2)
            art_x=right-art_width
            art_y=7
            if mode=='cinema': art_x=(w-art_width)//2
            featured=item or self.selected()
            self.put(5,'NOW PLAYING' if item else 'SELECTED',curses.A_DIM,art_x)
            if self.settings['album_art'] and self.art is not None:
                self.painter.draw(self.screen,self.art,art_y,art_x,art_width,art_height)
            elif self.settings['album_art']:
                self.frame(art_y,art_x,art_height,art_width,'♫')
            if featured:
                self.put(art_y+art_height+1,rendering.clip_text(featured['title'],art_width),curses.A_BOLD,art_x)
                self.put(art_y+art_height+2,rendering.clip_text(featured['artist'],art_width),curses.A_DIM,art_x)
            if mode!='cinema': text_right=art_x-3
        top=7
        panel=None
        if self.settings['visualizer'] and bottom-top>=8:
            height=min(self.settings['viz_height'],max(2,(bottom-top)//3))
            panel=(bottom-height,height)
            bottom-=height+1
        self.visuals.configure(self.settings if panel else dict(self.settings,visualizer=False))
        self.content_bounds=(top,bottom,left,text_right)
        if mode=='cinema':
            if item and self.player.document.lines:
                index=max(0,self.player.document.index(self.player.position+self.settings['offset']))
                self.put(bottom-1,rendering.clip_text(self.player.document.lines[index].text,w-8),accent,4)
        elif self.section=='Lyrics':
            # A derived window confines lyrics to the content panel beside artwork.
            if self.player.document.lines:
                try:
                    window=self.screen.derwin(max(4,bottom-top+3),max(8,text_right-left),top,left)
                    rendering.draw(window,self.player.document,self.player.position+self.settings['offset'],self.settings,0,bottom-top)
                except curses.error: pass
            else:
                for i,line in enumerate(self.player.document.plain.splitlines()[self.index:self.index+max(1,bottom-top)]):
                    self.put(top+i,rendering.clip_text(line,text_right-left),0,left)
        else:
            if self.section=='Queue': self.rows=self.player.queue.items
            if self.section=='History': self.rows=self.player.history
            self.index=max(0,min(self.index,len(self.rows)-1))
            available=max(1,bottom-top)
            start=max(0,min(self.index-available//2,len(self.rows)-available))
            self.list_start=start
            if not self.rows:
                title='Your music, one search away.' if self.section=='Search' else 'Nothing here yet.'
                self.put(top+1,title,curses.A_BOLD|accent,left)
                self.button(top+3,left,'[ Search songs, albums & playlists ]',self.search)
                if connected and top+5<bottom: self.button(top+5,left,'[ Open your playlists ]',lambda:self.goto('Playlists'))
                elif top+5<bottom: self.put(top+5,'Sign in above to see your library.',curses.A_DIM,left)
                if top+7<bottom: self.put(top+7,'Click a song to select it, then Play. Space pauses.',curses.A_DIM,left)
            if self.rows:
                width=max(10,text_right-left)
                self.put(top-1,'TITLE',curses.A_DIM,left+2)
                if width>35: self.put(top-1,'ARTIST',curses.A_DIM,left+int(width*.54)+2)
            for row,entry in enumerate(self.rows[start:start+available],top):
                index=start+row-top
                marker='✓' if index in self.marked else '▶' if item and entry.get('id')==item.get('id') else ' '
                width=max(10,text_right-left)
                title_width=max(8,int(width*.54))
                artist_width=max(0,width-title_width-10)
                text=f'{marker} '+rendering.clip_text(entry['title'],title_width-2).ljust(title_width-2)
                text+='  '+rendering.clip_text(entry['artist'],artist_width).ljust(artist_width)
                text+=' '+(stamp(entry['duration']) if entry.get('duration') else '     ')
                self.put(row,rendering.clip_text(text,width),curses.A_REVERSE if index==self.index else 0,left)
        visualizer.draw(self.screen,self.visuals,self.settings,panel)
        dock=h-7
        self.put(dock,'─'*(w-4),accent)
        title=(item['title']+'  ·  '+item['artist']) if item else 'Nothing playing'
        self.put(dock+1,title,curses.A_BOLD)
        duration=state['duration']; position=state['position']
        bar_width=max(8,w-21)
        filled=min(bar_width-1,max(0,int(position/max(1,duration)*(bar_width-1))))
        bar='━'*filled+'●'+'─'*(bar_width-filled-1)
        self.put(dock+2,stamp(position),curses.A_DIM)
        self.put(dock+2,bar,accent,9)
        self.put(dock+2,stamp(duration),curses.A_DIM,w-9)
        self.hits.append((dock+2,9,bar_width,lambda x:self.player.seek((x-9)/bar_width*duration,absolute=True)))
        self.button(dock+3,2,'[ < Prev ]',self.player.previous)
        self.button(dock+3,14,'[ Space '+('Play' if state['status']!='Playing' else 'Pause')+' ]',self.player.pause)
        self.button(dock+3,32,'[ Next > ]',self.player.next)
        volume_x=max(2,w-29)
        volume_y=dock+3 if w>=76 else h-3
        self.button(volume_y,volume_x,'[ - ]',lambda:self.player.volume(self.settings['volume']-5))
        self.put(volume_y,f"Volume {state['volume']:3}%",0,volume_x+6)
        self.button(volume_y,volume_x+19,'[ + ]',lambda:self.player.volume(self.settings['volume']+5))
        if w>=76:
            message=self.player.message if self.player.loading else self.notice or self.player.message
            self.put(h-3,message,curses.A_DIM)
        if self.settings['show_hints']:
            hint='Enter play · Space pause · / search · Esc back · ? shortcuts · q quit'
            if self.focus=='navigation': hint='SIDEBAR: '+self.QUICK_SECTIONS[self.nav_index]+' · ↑↓ choose · Enter open · Tab songs'
            self.put(h-2,hint,curses.A_DIM)
        if present: self.screen.refresh()

    def button(self,y,x,text,action,attr=0):
        self.put(y,text,attr or (curses.color_pair(1) if curses.has_colors() else 0),x)
        self.hits.append((y,x,len(text),action))

    def run(self):
        try:
            while self.running:
                self.poll(); self.draw()
                key=self.key()
                try:
                    if key in ('q',curses.KEY_F10,'\x03'):
                        if not self.settings['confirm_quit'] or self.confirm('Quit tmusic?'): self.running=False
                    elif key=='\t': self.focus='navigation' if self.focus=='songs' else 'songs'
                    elif key=='\x0b': self.navigate()
                    elif key=='\x1b': self.go_back()
                    elif isinstance(key,str) and key in '123456789': self.goto(self.QUICK_SECTIONS[int(key)-1])
                    elif self.focus=='navigation' and key in (curses.KEY_UP,curses.KEY_DOWN):
                        self.nav_index=(self.nav_index+(-1 if key==curses.KEY_UP else 1))%len(self.QUICK_SECTIONS)
                    elif self.focus=='navigation' and key in ('\n','\r',curses.KEY_ENTER): self.goto(self.QUICK_SECTIONS[self.nav_index])
                    elif key=='f': self.change_filter()
                    elif key=='g': self.discord_menu()
                    elif key=='i': self.accounts() if self.service.connected() else self.sign_in()
                    elif key in (curses.KEY_F1,'?'): self.help()
                    elif key in (curses.KEY_F2,self.settings['key_settings']): self.settings_menu()
                    elif key in (curses.KEY_F3,self.settings['key_search']): self.search()
                    elif key in (curses.KEY_F4,self.settings['key_actions']): self.actions()
                    elif key==self.settings['key_play_pause']: self.player.pause()
                    elif key==self.settings['key_next']: self.player.next()
                    elif key==self.settings['key_previous']: self.player.previous()
                    elif key==self.settings['key_queue']: self.goto('Queue')
                    elif key==self.settings['key_lyrics']: self.goto('Lyrics')
                    elif key==self.settings['key_visualizer']: self.apply_settings({'visualizer':not self.settings['visualizer']})
                    elif key=='c':
                        layouts=config.CHOICES['app_layout']; self.apply_settings({'app_layout':layouts[(layouts.index(self.settings['app_layout'])+1)%len(layouts)]})
                    elif key=='d': self.download_menu()
                    elif key in ('x',curses.KEY_IC):
                        if self.rows:
                            if self.index in self.marked: self.marked.remove(self.index)
                            else: self.marked.add(self.index)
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
                        _,mx,my,_,state=curses.getmouse()
                        if state & curses.BUTTON4_PRESSED: self.index=max(0,self.index-3)
                        elif state & getattr(curses,'BUTTON5_PRESSED',0): self.index+=3
                        elif state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED):
                            hit=next((hit for hit in self.hits if hit[0]==my and hit[1]<=mx<hit[1]+hit[2]),None)
                            if hit:
                                if my==self.screen.getmaxyx()[0]-5: hit[3](mx)
                                else: hit[3]()
                            else:
                                top,bottom,left,right=self.content_bounds
                                if top<=my<bottom and left<=mx<right and self.rows:
                                    index=min(len(self.rows)-1,self.list_start+my-top)
                                    if index==self.index and time.monotonic()-self.last_click<.4: self.open_selected()
                                    self.index=index; self.last_click=time.monotonic()
                except Exception as exc:
                    diagnostics.record('UI action failed',exc)
                    self.notice=str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Could not finish that action'
        finally:
            self.visuals.close()


def run(player,integrations):
    curses.wrapper(lambda screen:UI(screen,player,integrations).run())
