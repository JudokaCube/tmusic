"""Arrow-key terminal interface with searchable, categorized settings."""
import copy
import curses
import io
import json
from pathlib import Path
import time
import webbrowser

import requests
from . import config, rendering, visualizer, lyrics, diagnostics, updates
from .workspace import Workspace


def stamp(seconds):
    seconds = max(0,int(seconds))
    return f'{seconds//60}:{seconds%60:02}'

def label(key):
    names={'app_layout':'Screen layout','dock_browse':'Browse panel layout','dock_cinema':'Cinema panel layout','inline_lyrics':'Browse lyrics','cinema_lyrics':'Cinema lyrics','cinema_visualizer':'Cinema visualizer','oauth_client_id':'Google OAuth client ID','oauth_client_secret':'Google OAuth client secret','discord_client_id':'Custom Discord application','viz_source':'Audio capture source','viz_backend':'Audio capture method','fps':'Refresh rate','offset':'Lyric timing','cache_mb':'Cache size (MB)'}
    if key in names: return names[key]
    if key.startswith('key_'): return key[4:].replace('_',' ').capitalize()+' shortcut'
    return key.removeprefix('viz_').removeprefix('key_').replace('_',' ').capitalize()

HELP = {
    'session_reconnect':'Renew a rejected browser session automatically. Never switches Google accounts or retries edits.',
    'menu_border':'Frame style for menus and dialogs.',
    'menu_highlight':'Use the theme colour, reverse video or bold for the selected row.',
    'menu_marker':'Symbol beside the selected menu item.',
    'menu_width':'Preferred popup width. Menus always fit the terminal.',
    'menu_counts':'Show your position and the number of matching items.',
    'discord_client_id':'Optional public application ID. Leave the default to use tmusic. Never enter a bot token.',
    'check_updates':'Check the official GitHub repository at startup, at most once per day. F8 checks or installs manually.',
    'discord_idle':'Show customizable activity while stopped or when paused track activity is hidden.',
    'discord_idle_name':'Application name used in idle Discord activity.',
    'discord_idle_details':'First line of idle activity. Supports {status}.',
    'discord_idle_state':'Second line of idle activity. Supports {status}.',
    'discord':'Share your listening activity with the Discord desktop app. Off by default.',
    'browser':'Browser whose YouTube login will be imported when you choose Connect signed-in browser.',
    'browser_profile':'Optional browser profile name or path. Leave blank to use its default profile.',
    'account':'Named local account slot. Changing this switches the active YouTube account.',
    'oauth_client_id':'Optional Google TV/limited-input OAuth client ID. Browser-session login needs no client ID.',
    'oauth_client_secret':'Optional Google OAuth client secret. Stored in your private settings file.',
    'crossfade':'Seconds of overlap between tracks. Zero uses mpv gapless playback.',
    'viz_backend':'Capture only the player audio through PulseAudio or PipeWire-Pulse.',
    'cache':'Keep lyrics locally to reduce requests.',
    'audio_device':'Choose a device from Settings → Audio output.',
    'lastfm_api_key':'Your Last.fm API credentials, then connect in Account & integrations.',
    'listenbrainz':'Store your ListenBrainz token using Account & integrations first.',
    'offset':'Lyric timing adjustment in seconds. Positive values show lyrics earlier.',
    'sleep_minutes':'Pause playback after this many minutes. Saving settings restarts the timer.',
}


class UI(Workspace):
    SECTIONS = ['Search','Home','Charts','Liked songs','Library songs','Albums','Artists',
                'Playlists','Queue','Downloads','History','Local music','Lyrics','View & layout','Playback options','Download activity','Settings','Updates','Account & integrations','Help','Quit']
    def __init__(self, screen, player, integrations):
        self.screen, self.player, self.integrations = screen,player,integrations
        self.settings, self.service = player.settings,player.service
        self.rows = []
        self.marked=set()
        self.hits=[]
        self.last_click=0
        self.list_start=0
        self.content_bounds=(0,0,0,0)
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
        self.update_info=None
        self.update_job=None
        self.update_message='Not checked yet'
        if self.settings['check_updates'] and not self.settings['offline']:
            self.update_job=self.player.pool.submit(updates.check)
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
        curses.mousemask(curses.BUTTON1_PRESSED|curses.BUTTON1_RELEASED|getattr(curses,'REPORT_MOUSE_POSITION',0)|curses.BUTTON4_PRESSED|getattr(curses,'BUTTON5_PRESSED',0) if self.settings['mouse'] else 0)
        self.screen.timeout(max(16,int(1000/self.settings['fps'])))

    def put(self,y,text,attr=0,x=2):
        h,w = self.screen.getmaxyx()
        if 0<=y<h-1 and 0<=x<w-1:
            try: self.screen.addstr(y,x,rendering.clip_text(str(text),w-x-1),attr)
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
            self.draw(present=False)
            h,w=self.screen.getmaxyx()
            width=max(1,min(76,w-4));height=min(8,h-2)
            x=max(0,(w-width)//2);y=max(0,(h-height)//2)
            self.frame(y,x,height,width,title)
            value=rendering.clip_text(('*'*len(text) if secret else text),max(0,width-7),tail=True)
            self.put(y+2,value+'▏',curses.A_BOLD,x+3)
            self.put(y+height-2,rendering.clip_text('Enter save · Esc cancel · Ctrl+U clear',max(0,width-6)),curses.A_DIM,x+3)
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
        offset=0
        while self.running:
            self.draw(present=False)
            h,w=self.screen.getmaxyx()
            if h<12 or w<40:
                self.draw()
                if self.key() in ('\x1b','\n','\r'): return
                continue
            width=max(1,min(76,w-4))
            lines=textwrap.wrap(str(text),max(10,width-6))
            height=min(h-2,len(lines)+5)
            y=max(0,(h-height)//2);x=max(0,(w-width)//2)
            self.frame(y,x,height,width,title)
            count=max(1,height-4)
            offset=min(offset,max(0,len(lines)-count))
            for row,line in enumerate(lines[offset:offset+count],y+2): self.put(row,line,0,x+3)
            hint='↑↓ scroll · Enter / Esc close' if len(lines)>count else 'Enter / Esc close'
            self.put(y+height-2,rendering.clip_text(hint,width-6),curses.A_DIM,x+3)
            self.screen.refresh()
            key=self.key()
            if key in ('\n','\r','\x1b',curses.KEY_ENTER): return
            if key in (curses.KEY_DOWN,curses.KEY_NPAGE): offset=min(max(0,len(lines)-count),offset+(count if key==curses.KEY_NPAGE else 1))
            elif key in (curses.KEY_UP,curses.KEY_PPAGE): offset=max(0,offset-(count if key==curses.KEY_PPAGE else 1))


    def background(self,fn,callback=None):
        if self.job:
            self.notice = 'Please wait for the current request to finish'
            return
        self.job = (self.player.pool.submit(fn),callback)
        self.notice = 'Loading…'

    def poll(self):
        future=getattr(self,'update_job',None)
        if future and future.done():
            self.update_job=None
            try:
                self.update_info=future.result()
                self.update_message=('Update available: '+self.update_info['version']) if updates.available(self.update_info) else 'You are up to date'
                if updates.available(self.update_info): self.notice=self.update_message+' · F8 Updates'
            except Exception:
                self.update_message='Could not check GitHub. Try again from Updates.'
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
                self.notice = str(exc) if isinstance(exc,ValueError) else 'Request failed. Check your connection and try again.'
                self.message('Could not finish',self.notice)
        selected=self.selected()
        if selected and selected.get('kind') in ('songs','videos') and selected.get('id') and not self.settings['offline']:
            if selected['id']!=self.warm_id:
                self.warm_id=selected['id']; self.warm_at=time.monotonic()
            elif time.monotonic()-self.warm_at>.15 and (self.warm_job is None or self.warm_job.done()):
                self.warm_at=float('inf')
                self.warm_job=self.player.pool.submit(self.service.resolve,copy.deepcopy(selected))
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
        self.background(lambda:self.service.search(query),self.search_results)
        self.notice='Searching…'

    def search_results(self,rows,context=None):
        self.show_rows(rows,context)
        self.workspace_focus='songs';self.focus='songs'
        self.notice=f'{len(rows)} results'
        from .docking import leaves
        hidden_results=self.settings['dock_browse'] and 'songs' not in leaves(self.settings['dock_browse'])
        if self.settings['app_layout']!='cinema' and not hidden_results: return
        if not rows:
            self.message('Search','No results. Try another search.');return
        while self.running:
            pick=self.menu(context['title'] if context else 'Search results',
                           [item['title']+' · '+item['artist'] for item in rows])
            if pick is None: return
            self.index=pick
            item=rows[pick]
            if not item.get('id'):
                self.background(lambda:self.service.expand(item),lambda items:self.search_results(items,item))
                return
            action=self.menu(item['title'],['Play now','Add to queue','Play next'])
            if action==0:
                self.player.play_items([item]);return
            if action==1: self.enqueue_selected(item=item)
            elif action==2: self.enqueue_selected(next=True,item=item)

    def updates_menu(self):
        while self.running:
            self.poll()
            options=['Check GitHub now','Install available update',
                     'Automatic checks: '+('On' if self.settings['check_updates'] else 'Off')]
            pick=self.menu('Updates · '+getattr(self,'update_message','Not checked yet'),options)
            if pick is None: return
            if pick==2:
                self.apply_settings({'check_updates':not self.settings['check_updates']});continue
            if self.settings['offline']:
                self.message('Offline mode','Turn off offline mode to check GitHub or install an update.');continue
            if pick==0:
                self.update_job=self.player.pool.submit(lambda:updates.check(force=True))
                self.update_message='Checking GitHub…'
                self.wait_update()
            elif not getattr(self,'update_info',None) or not updates.available(self.update_info):
                self.message('Updates','Check GitHub first. No newer version is ready to install.')
            elif self.confirm('Install tmusic '+self.update_info['version']+' from GitHub?'):
                future=self.player.pool.submit(updates.install,dict(self.update_info))
                while not future.done() and self.running:
                    self.draw(present=False)
                    self.put(5,'Installing update… Keep tmusic open.',curses.A_BOLD)
                    self.screen.refresh();self.key()
                if future.done():
                    try: self.message('Update installed',future.result())
                    except Exception as exc: self.message('Update failed',str(exc))
                return

    def wait_update(self):
        while getattr(self,'update_job',None) and self.running:
            self.poll()
            self.draw(present=False)
            self.put(5,self.update_message,curses.A_BOLD)
            self.screen.refresh()
            if self.key()=='\x1b': return

    def suggestions(self,values):
        values = [v if isinstance(v,str) else v.get('text','') for v in values]
        choice = self.menu('Suggestions',values)
        if choice is not None: self.background(lambda:self.service.search(values[choice]),self.show_rows)

    def accounts(self):
        values = ['Sign in with default browser','Connect signed-in browser','Google OAuth (advanced)',
                  'Switch account','Disconnect current account','Connect ListenBrainz','Connect Last.fm',
                  'Finish Last.fm connection','Discord activity / connection test','Settings','Scrobbling status']
        choice = self.menu('Account & integrations — '+self.settings['account'],values)
        if choice is None: return
        if choice==0: self.sign_in()
        elif choice==1:
            if self.confirm('Import YouTube cookies from '+self.settings['browser']+' into this account?'):
                self.background(self.service.connect_browser)
        elif choice==2: self.sign_in(oauth=True)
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
        elif choice==10:
            scrobbler=self.integrations.scrobbler
            lines=[name+': '+(scrobbler.messages.get(name,'Enabled; waiting for a song') if self.settings[key] else 'Off')
                   for name,key in [('Last.fm','lastfm'),('ListenBrainz','listenbrainz')]]
            self.message('Scrobbling status','. '.join(lines))

    def discord_menu(self):
        while self.running:
            self.draw(present=False)
            h,w=self.screen.getmaxyx()
            if h<15 or w<50:
                self.draw()
                if self.key()=='\x1b': return
                continue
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
        if self.workspace_enabled() and getattr(self,'workspace_focus','songs')=='queue':
            items=self.player.queue.items
            index=getattr(self,'workspace_queue_index',0)
            return items[index] if 0<=index<len(items) else None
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

    def enqueue_selected(self,next=False,item=None):
        item=item or self.selected()
        if not item: return
        def add(items):
            with self.player.lock: self.player.queue.add(items,next=next)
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
            'Sleep timer','Search filter','Downloads','Mark / unmark song','Account & integrations','Settings','Quit']
        if not self.service.connected():
            actions=[a for a in actions if a not in ('Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist','Add to playlist','Create playlist','Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist','Move down in this playlist','Save queue as YouTube playlist')]
        if self.section!='Queue': actions=[a for a in actions if a not in ('Move up in queue','Move down in queue','Remove from queue')]
        if not self.context: actions=[a for a in actions if 'this playlist' not in a]
        if not item: actions=[a for a in actions if a not in ('Play / open','Play next','Add to queue','Start radio','Related music','Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist','Add to playlist','Rename playlist','Delete playlist','Mark / unmark song')]
        if item and item.get('kind') not in ('artists','artist'): actions=[a for a in actions if a not in ('Follow artist','Unfollow artist')]
        if not self.context and (not item or item.get('kind') not in ('playlist','playlists')): actions=[a for a in actions if a not in ('Rename playlist','Delete playlist')]
        groups={
            'Likes & library':['Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist'],
            'Playlists':['Add to playlist','Create playlist','Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist','Move down in this playlist'],
            'Queue tools':['Move up in queue','Move down in queue','Remove from queue','Clear queue','Save queue as YouTube playlist','Export queue','Import queue'],
            'Lyrics tools':['Retry lyrics','Load lyric file','Translate lyrics'],
            'More tools':['Clear listening history','Clear cache','Shuffle','Repeat','Sleep timer','Search filter','Account & integrations','Settings','Quit'],
        }
        action=self.action_menu(actions,groups,item)
        if action is None: return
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
            if self.confirm('Clear cached lyrics?'):
                for folder in ('lyrics',):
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
        elif action=='Mark / unmark song':
            if item:
                if self.index in self.marked: self.marked.remove(self.index)
                else: self.marked.add(self.index)
        elif action=='Quit': self.goto('Quit')

    def action_menu(self,actions,groups,item):
        grouped={name:[a for a in values if a in actions] for name,values in groups.items()}
        nested={a for values in grouped.values() for a in values}
        direct=[a for a in actions if a not in nested]
        choices=direct+[name+'…' for name,values in grouped.items() if values]
        while self.running:
            pick=self.menu('Song options'+(' — '+item['title'] if item else ''),choices)
            if pick is None: return None
            selected=choices[pick]
            if selected in direct: return selected
            name=selected[:-1]
            action=self.menu(name,grouped[name])
            if action is not None: return grouped[name][action]
        return None

    def help(self):
        pages={
            'Start playing music': 'Press / or F3 to search. Type a song or artist and press Enter. Use the up and down arrows to choose a result, then Enter to play it. Enter opens albums and playlists too.',
            'Pause, skip and change volume': 'Space pauses or resumes. + makes music louder; - makes it quieter. n skips, p goes back and r restarts the song. a adds the selected song to the queue; Shift+N puts it next. You can also click the controls at the bottom.',
            'Find a feature': 'F5 opens Menu for your library, queue, downloads and playback options. F6 opens View. F4 opens options for the selected song. Every menu supports typing to find an option, arrows to choose and Enter to select. Esc goes back.',
            'Update tmusic': 'Press F8 or open Menu → Updates. Check GitHub, then Install available update. Restart tmusic after installation. Automatic checks run at most once per day and can be disabled in Settings → Updates. Offline mode prevents update checks.',
            'Arrange panels': 'Press F7 for the visual layout editor. Click a panel or press its number to select it. Arrows move it, +/- resize it, and u undoes. Drag a panel onto a highlighted edge to dock it. Add and Presets each open a single picker. Enter saves all changes; Esc cancels. Browse and Cinema keep separate layouts.',
            'Change the view': 'The numbered tabs are always visible: 1 Browse, 2 Cinema, 3 Lyrics, 4 Queue, 5 Downloads, 6 Settings. Press l to toggle lyrics and v to toggle the visualizer within Browse or Cinema. Each view remembers its choices. Esc or 1 returns to Browse. F6 offers extra layouts including Split and Compact.',
            'Save music for offline listening': 'Select a song and press d. Choose Save song, Save entire collection or Save all songs shown. To choose several songs, press x on each one, then d. Saved songs appear in Menu → Downloads.',
            'Connect your Google account': 'Click Sign in with Google, finish signing in in your browser and keep that window open. Your playlists then appear in the app. You can search and play music without signing in.',
            'Change settings': 'F2 opens Settings. Choose Search all settings and type what you want to change, such as volume, theme or Discord. Select a result and choose its new value. Changes save immediately.',
            'All keyboard shortcuts': '',
        }
        while self.running:
            choice=self.menu('Help — what would you like to do?',list(pages))
            if choice is None: return
            title=list(pages)[choice]
            if title=='All keyboard shortcuts':
                shortcuts=['F1 / ?: help','F2: settings','F3: search','F4: song options','F5: main menu','F6: view and layout','F7: arrange panels',
                    'F8: check or install updates','↑ / ↓: choose a song · Enter: play or open','Space: pause / resume · + / -: volume',
                    '< / >: previous / next · ← / →: seek','a: add to queue · Shift+N: play next · r: restart','c: now playing / library · d: download · x: mark song',
                    '1 Browse · 2 Cinema · 3 Lyrics · 4 Queue · 5 Downloads · 6 Settings', 'Tab: library / songs','Esc: back · q: quit']
                shortcuts += [label(k)+': '+('Space' if v==' ' else v) for k,v in self.settings.items() if k.startswith('key_')]
                self.menu('Keyboard shortcuts',shortcuts)
            else: self.message(title,pages[title])

    def frame(self,y,x,height,width,title=''):
        h,w=self.screen.getmaxyx()
        y=max(0,y);x=max(0,x)
        height=min(height,h-y-1);width=min(width,w-x-1)
        if min(height,width)<3: return
        attr=curses.color_pair(1) if curses.has_colors() else curses.A_DIM
        style=self.settings.get('menu_border','rounded')
        tl,tr,bl,br,horizontal,vertical={
            'rounded':('╭','╮','╰','╯','─','│'),
            'line':('┌','┐','└','┘','─','│'),
            'double':('╔','╗','╚','╝','═','║'),
            'none':(' ',' ',' ',' ',' ',' '),
        }[style]
        self.put(y,tl+horizontal*(width-2)+tr,attr,x)
        for row in range(y+1,y+height-1):
            self.put(row,vertical+' '*(width-2)+vertical,attr,x)
        self.put(y+height-1,bl+horizontal*(width-2)+br,attr,x)
        if title: self.put(y,' '+rendering.clip_text(title,width-6)+' ',attr|curses.A_BOLD,x+2)

    def menu_selection(self):
        style=self.settings.get('menu_highlight','accent')
        if style=='bold': return curses.A_BOLD
        if style=='accent' and curses.has_colors() and curses.COLOR_PAIRS>3:
            return curses.color_pair(3)|curses.A_BOLD
        return curses.A_REVERSE

    def menu(self,title,values,index=0,description=None,search_terms=None,query_state=None):
        if not values: return None
        query=query_state[0] if query_state else ''
        searchable=[(str(value)+' '+(search_terms[i] if search_terms else '')).casefold() for i,value in enumerate(values)]
        last_query=None
        choices=[]
        index=max(0,min(index or 0,len(values)-1))
        while self.running:
            h,w=self.screen.getmaxyx()
            if h<12 or w<40:
                self.draw()
                if self.key()=='\x1b': return None
                continue
            if query!=last_query:
                words=query.casefold().split()
                choices=[i for i,text in enumerate(searchable) if all(word in text for word in words)]
                last_query=query
            if index not in choices: index=choices[0] if choices else -1
            self.draw(present=False)
            width=max(1,min({'compact':60,'balanced':90,'wide':120}[self.settings.get('menu_width','balanced')],w-4)); height=max(1,min(h-4,len(choices)+7))
            x=max(0,(w-width)//2); y=max(0,(h-height)//2)
            self.frame(y,x,height,width,title[:width-6])
            self.put(y+1,rendering.clip_text('⌕ '+(query or 'Type to filter…'),width-4),curses.A_DIM,x+2)
            count=max(1,height-5)
            offset=choices.index(index) if index in choices else 0
            start=max(0,min(offset-count//2,len(choices)-count))
            visible=choices[start:start+count]
            for row,entry in enumerate(visible,y+2):
                marker={'bar':'▎ ','chevron':'› ','dot':'● ','none':'  '}[self.settings.get('menu_marker','bar')]
                text=(marker if entry==index else '  ')+str(values[entry])
                self.put(row,rendering.pad_text(text,width-4),self.menu_selection() if entry==index else 0,x+2)
            if not choices: self.put(y+2,'No matches',curses.A_DIM,x+2)
            if self.settings.get('menu_counts',True):
                count_text=f' {offset+1 if choices else 0} / {len(choices)} '
                self.put(y+height-1,count_text,curses.A_DIM,x+width-len(count_text)-3)
            hint=description(index) if description and index>=0 else 'Click or type to find · ↑↓ choose · Enter select · Esc close'
            self.put(y+height-2,rendering.clip_text(hint,width-4),curses.A_DIM,x+2)
            self.screen.refresh()
            key=self.key()
            if query_state is not None: query_state[0]=query
            if key=='\x1b': return None
            if key in ('\n','\r',curses.KEY_ENTER): return index if index>=0 else None
            if key in (curses.KEY_BACKSPACE,'\x7f','\b'): query=query[:-1]
            elif key=='\x15': query=''
            elif key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
                delta={curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-count,curses.KEY_NPAGE:count}[key]
                if choices: index=choices[max(0,min(len(choices)-1,offset+delta))]
            elif key==curses.KEY_HOME and choices: index=choices[0]
            elif key==curses.KEY_END and choices: index=choices[-1]
            elif key==curses.KEY_MOUSE:
                try:
                    _,mx,my,_,state=curses.getmouse()
                    if state & (curses.BUTTON4_PRESSED|getattr(curses,'BUTTON5_PRESSED',0)):
                        delta=-3 if state & curses.BUTTON4_PRESSED else 3
                        if choices: index=choices[max(0,min(len(choices)-1,offset+delta))]
                    elif x<=mx<x+width and y+2<=my<y+2+len(visible):
                        index=visible[my-y-2]
                        if state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED): return index
                except curses.error: pass
            elif isinstance(key,str) and key.isprintable(): query+=key
        return None

    def setting_value(self, key):
        value=self.settings[key]
        if key in ('dock_browse','dock_cinema'): return 'Custom' if value else 'Automatic'
        if key in config.SECRETS: return 'Set' if value else 'Not set'
        if isinstance(value,bool): return 'On' if value else 'Off'
        if key=='discord_client_id' and value==config.DEFAULTS[key]: return 'tmusic (default)'
        return 'Space' if value==' ' else str(value) if value!='' else 'Not set'

    def settings_menu(self):
        categories=list(config.CATEGORIES)
        index=0
        while self.running:
            values=['Search all settings']+categories+['Presets','Backup & restore','Audio output']
            pick=self.menu('Settings · Changes save immediately',values,index,search_terms=['']+[' '.join(label(k)+' '+k for k in config.CATEGORIES[c]) for c in categories]+['','',''])
            if pick is None: return
            index=pick
            if pick==0:
                self.setting_list('Search settings',list(config.DEFAULTS),search=True)
            elif pick<=len(categories):
                category=categories[pick-1]
                self.setting_list(category,config.CATEGORIES[category])
            elif values[pick]=='Presets':
                presets=config.APPEARANCE['presets']|config.APPEARANCE['visualizer_presets']
                choice=self.menu('Presets',list(presets))
                if choice is not None: self.apply_settings(presets[list(presets)[choice]])
            elif values[pick]=='Backup & restore':
                choice=self.menu('Backup & restore',['Export settings','Import settings','Reset defaults'])
                if choice==0:
                    path=self.prompt('Export settings to JSON')
                    if path: config.export(path,self.settings)
                elif choice==1:
                    path=self.prompt('Import settings from JSON')
                    if path: self.apply_settings(config.import_settings(path))
                elif choice==2 and self.confirm('Reset settings?'): self.apply_settings(config.DEFAULTS)
            else:
                devices=self.player.engine.command('get_property','audio-device-list') or []
                choice=self.menu('Audio output',[d['description'] for d in devices])
                if choice is not None: self.apply_settings({'audio_device':devices[choice]['name']})

    def setting_list(self,title,keys,search=False):
        index=0
        query_state=['']
        while self.running:
            categories={k:category for category,items in config.CATEGORIES.items() for k in items}
            values=[label(k)+'  ·  '+self.setting_value(k)+(('  —  '+categories.get(k,'')) if search else '') for k in keys]
            pick=self.menu(title,values,index,description=lambda i:HELP.get(keys[i],'Enter change · Esc back'),
                           search_terms=[k+' '+HELP.get(k,'') for k in keys],query_state=query_state)
            if pick is None: return
            index=pick
            self.edit_value(keys[pick],1)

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
            if key in ('dock_browse','dock_cinema'):
                self.layout_editor(key);return
            value=self.settings[key]
            choices=config.CHOICES.get(key)
            if key=='viz_source': choices=visualizer.sources()
            if isinstance(value,bool): value=not value
            elif choices:
                current=choices.index(value) if value in choices else 0
                pick=self.menu(label(key),[str(v) for v in choices],current)
                if pick is None: return
                value=choices[pick]
            else:
                answer=self.prompt(label(key),value,secret=key in config.SECRETS)
                if answer is None: return
                value=type(config.DEFAULTS[key])(answer)
            self.apply_settings({key:value})
        except Exception as exc: self.message('Could not change setting',str(exc))

    QUICK_SECTIONS=['Search','Home','Cinema','Queue','Playlists','Liked songs','Downloads','Settings','History','Local music','Lyrics','View & layout']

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
        if section=='Quit':
            if not self.settings['confirm_quit'] or self.confirm('Quit tmusic?'): self.running=False
            return
        utilities={'Cinema':lambda:self.activate_tab(2),'View & layout':self.view_menu,'Playback options':self.playback_menu,'Download activity':self.download_progress,'Updates':self.updates_menu,'Settings':self.settings_menu,'Account & integrations':self.accounts,'Help':self.help}
        if section in utilities: return utilities[section]()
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

    def view_menu(self):
        layouts=['library','split','cinema','compact']
        names=['Library — browse songs and playlists','Split — songs beside lyrics','Cinema — song details with optional panels','Compact — hide the sidebar']
        while self.running:
            options=[('● ' if self.settings['app_layout']==layout else '  ')+name for layout,name in zip(layouts,names)]
            options+=['Lyrics in this view: '+('On' if self.settings[self.panel_key('lyrics')] else 'Off'),'Visualizer in this view: '+('On' if self.settings[self.panel_key('visualizer')] else 'Off'),'Arrange panels (F7)','More appearance settings','Use standard layout (reset arrangement)']
            choice=self.menu('View',options)
            if choice is None: return
            if choice<4:
                self.apply_settings({'app_layout':layouts[choice]} | ({'inline_lyrics':True} if layouts[choice]=='split' else {}))
                return
            if choice==4: self.toggle_panel('lyrics')
            if choice==5: self.toggle_panel('visualizer')
            elif choice==6: self.layout_editor()
            elif choice==7: self.setting_list('Appearance',config.CATEGORIES['Appearance'])
            elif choice==8:
                self.save_workspace(self.workspace_key_name(),{})
                return

    def playback_menu(self):
        self.setting_list('Playback',config.CATEGORIES['Playback']+config.CATEGORIES['Sound'])

    def navigate(self):
        pick=self.menu('Menu — browse and manage your music',self.SECTIONS)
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

    def sign_in(self,oauth=False):
        import threading
        cancelled=threading.Event()
        progress=['Opening your default browser…']
        future=self.player.pool.submit(self.service.oauth if oauth else self.service.login_browser,cancelled,lambda text:progress.__setitem__(0,text))
        try:
            while not future.done() and self.running:
                self.draw(present=False)
                h,w=self.screen.getmaxyx()
                import textwrap
                width=max(1,min(76,w-4));height=min(12,h-2)
                x=max(0,(w-width)//2);y=max(0,(h-height)//2)
                self.frame(y,x,height,width,'Google OAuth' if oauth else 'Google sign-in')
                lines=textwrap.wrap(progress[0],max(1,width-6))
                for row,line in enumerate(lines[:max(0,height-5)],y+2): self.put(row,line,0,x+3)
                self.put(y+height-2,'Esc cancel',curses.A_DIM,x+3)
                self.screen.refresh()
                if self.key()=='\x1b':
                    cancelled.set()
                    self.notice='Sign-in cancelled'
                    return
            if not self.running:
                cancelled.set()
                return
            self.notice=future.result()
            self.goto('Playlists')
        except Exception as exc:
            self.notice=str(exc) if isinstance(exc,ValueError) else 'Could not sign in; try again from Account'
            self.message('Google sign-in failed',self.notice)
        finally:
            if not future.done(): cancelled.set()

    def draw_lyrics(self,top,bottom,left,right):
        if bottom<=top or right-left<8: return
        if self.player.document.lines:
            try:
                window=self.screen.derwin(bottom-top+3,right-left,top,left)
                rendering.draw(window,self.player.document,self.player.position+self.settings['offset'],self.settings,0,bottom-top)
            except curses.error: pass
        else:
            lines=self.player.document.plain.splitlines() or ['Lyrics appear here when available.']
            start=0
            if self.section=='Lyrics':
                self.index=max(0,min(self.index,max(0,len(lines)-(bottom-top))))
                start=self.index
            for row,line in enumerate(lines[start:start+bottom-top],top): self.put(row,rendering.clip_text(line,right-left),curses.A_DIM,left)

    def activate_tab(self, number):
        if number==6:
            self.settings_menu(); return
        if number==2:
            self.apply_settings({'app_layout':'cinema'}); return
        if self.settings['app_layout']=='cinema': self.apply_settings({'app_layout':'library'})
        if number==1:
            if self.section in ('Lyrics','Queue','Downloads'):
                if self.job: self.job[0].cancel();self.job=None
                saved=getattr(self,'browse_view',None)
                if saved:
                    self.section,self.rows,self.index,self.context=saved
                else:
                    self.section='Search';self.rows=[];self.index=0;self.context=None
                self.marked.clear()
            self.focus='songs'
            return
        if self.section not in ('Lyrics','Queue','Downloads'):
            self.browse_view=(self.section,list(self.rows),self.index,self.context)
        self.goto({3:'Lyrics',4:'Queue',5:'Downloads'}[number])

    def panel_key(self, panel):
        if self.settings['app_layout']=='cinema': return 'cinema_'+panel
        return 'inline_lyrics' if panel=='lyrics' else 'visualizer'

    def toggle_panel(self, panel):
        key=self.panel_key(panel)
        changes={key:not self.settings[key]}
        layout_key=self.workspace_key_name()
        tree=self.settings[layout_key]
        if tree:
            from . import docking
            if panel not in docking.leaves(tree):
                changes.update({layout_key:docking.dock(tree,panel,None,'right'),key:True})
        self.apply_settings(changes)

    def panel_controls(self, row):
        for x,panel,key in ((2,'lyrics','key_lyrics'),(25,'visualizer','key_visualizer')):
            enabled=self.settings[self.panel_key(panel)]
            text=f"{self.settings[key]} {panel.title()}: {'On' if enabled else 'Off'}"
            self.button(row,x,text,lambda name=panel:self.toggle_panel(name),curses.A_DIM)

    def audio_config(self, enabled):
        pid=getattr(getattr(self.player.engine,'process',None),'pid',0)
        return dict(self.settings,visualizer=enabled,_viz_pid=pid if isinstance(pid,int) else 0)

    def draw(self,present=True):
        h,w=self.screen.getmaxyx()
        rendering.chrome(self.screen,self.settings)
        self.hits=[]
        self.content_bounds=(0,0,0,0)
        self.seek_row=-1
        self.workspace_rects={}
        if h<18 or w<50:
            self.visuals.configure(self.audio_config(False))
            self.put(1,'tmusic — enlarge terminal to 50 × 18')
            self.put(3,'Space pause · +/- volume · q quit')
            if present: self.screen.refresh()
            return
        accent=curses.color_pair(1)|curses.A_BOLD if curses.has_colors() else curses.A_BOLD
        state=self.player.status();item=state['track']
        cinema=self.settings['app_layout']=='cinema'
        dock=h-6
        if cinema:
            self.draw_cinema(state,accent)
            if present: self.screen.refresh()
            return
        self.button(1,2,'tmusic Menu',self.navigate,accent)
        if w>=65: self.button(1,15,'F6 View',self.view_menu)
        if w>=100: self.button(1,39,'F7 Arrange',self.layout_editor)
        if w>=80: self.button(1,25,'F8 Update!' if updates.available(getattr(self,'update_info',None)) else 'F8 Updates',self.updates_menu)
        self.button(1,w-25,'i Account' if self.service.connected() else 'i Sign in',self.accounts if self.service.connected() else self.sign_in)
        self.button(1,w-12,'? Help',self.help)
        self.panel_controls(2)
        sidebar=20 if w>=80 and self.settings['app_layout']!='compact' else 0
        labels=['1 Browse','2 Cinema','3 Lyrics','4 Queue','5 Downloads','6 Settings']
        active={'Lyrics':3,'Queue':4,'Downloads':5}.get(self.section,1)
        tab_rows=0 if sidebar else 1 if w>=78 else 2
        for index,label_text in enumerate(labels if not sidebar else []):
            columns=6 if tab_rows==1 else 3
            column=index%columns;row=3+index//columns
            x=2+column*((w-4)//columns)
            self.button(row,x,label_text,lambda n=index+1:self.activate_tab(n),
                        self.menu_selection() if active==index+1 else curses.A_DIM)
        if self.settings['dock_browse'] and active==1:
            if getattr(self,'job',None): self.put(4+tab_rows,self.notice,curses.A_DIM)
            self.draw_workspace(state,5+tab_rows,h-3,accent)
            self.put(h-2,'Drag headings · Tab focus · F7 layout · / search · q quit',curses.A_DIM)
            if present: self.screen.refresh()
            return
        heading_row=4+tab_rows
        top=heading_row+2
        bottom=dock-1
        left=sidebar+4 if sidebar else 3;right=w-4
        if sidebar:
            self.frame(heading_row,1,bottom-heading_row+1,sidebar,'LIBRARY')
            sections=self.QUICK_SECTIONS
            capacity=max(1,bottom-heading_row-2)
            selected=self.nav_index if self.focus=='navigation' else sections.index(self.section) if self.section in sections else 0
            start=max(0,min(selected-capacity+1,len(sections)-capacity))
            for row,section in enumerate(sections[start:start+capacity],heading_row+2):
                index=start+row-heading_row-2
                shortcut={'Search':'/','Cinema':'2','Queue':'4','Downloads':'5','Settings':'6','Lyrics':'3'}.get(section,' ')
                self.button(row,3,rendering.pad_text(shortcut+' '+section,sidebar-4),lambda name=section:self.goto(name),
                            self.menu_selection() if self.focus=='navigation' and self.nav_index==index else accent if self.section==section else 0)
            self.put(heading_row+1,f'{start+1}-{min(len(sections),start+capacity)} / {len(sections)}',curses.A_DIM,3)
        heading=self.context['title'] if self.context else self.section
        self.frame(heading_row,left-1,bottom-heading_row+1,w-left-1,rendering.clip_text(heading,w-left-25) if self.section=='Search' and not self.context else heading)
        if self.section=='Search' and not self.context:
            self.button(heading_row,w-21,self.settings['search_filter'].title()+' ▾',self.change_filter,curses.A_DIM)
        if self.section=='Lyrics':
            self.button(heading_row+1,left,self.settings['key_actions']+' Lyrics tools',self.actions)
        elif self.rows:
            self.button(heading_row+1,left,'Enter '+('Play' if self.selected() and self.selected().get('id') else 'Open'),self.open_selected)
            self.button(heading_row+1,left+13,self.settings['key_actions']+' Options',self.actions)
            self.button(heading_row+1,left+25,'d Save',self.download_menu)
            if w-left>57 and not (self.settings['inline_lyrics'] and active==1 and right-left>=64):
                self.button(heading_row+1,left+35,'x '+(f'{len(self.marked)} marked' if self.marked else 'Mark'),self.mark_selected)
        else:
            self.put(heading_row+1,'/ Search for a song or artist',curses.A_DIM,left)
        panel=None
        if self.settings['visualizer'] and bottom-top>=7:
            height=min(self.settings['viz_height'],max(2,(bottom-top)//3))
            panel=(bottom-height,height)
            bottom-=height+1
        self.visuals.configure(self.audio_config(bool(panel and state['status']=='Playing')))
        text_right=right
        if self.settings['inline_lyrics'] and active==1 and right-left>=64:
            divider=left+(right-left)//2
            text_right=divider-2
            for row in range(top-1,bottom): self.put(row,'│',curses.A_DIM,divider)
            self.put(top-1,'LYRICS',curses.A_DIM,divider+2)
            self.draw_lyrics(top,bottom,divider+2,right)
        elif self.settings['inline_lyrics'] and active==1 and bottom-top>=2:
            lyric_top=top+max(1,(bottom-top)//2)
            if bottom-top>=5:
                self.put(lyric_top-1,'─'*(right-left),curses.A_DIM,left)
                self.put(lyric_top-1,' LYRICS ',curses.A_DIM,left+2)
            self.draw_lyrics(lyric_top,bottom,left,right)
            bottom=lyric_top-(1 if bottom-top>=5 else 0)
        self.content_bounds=(top,bottom,left,text_right)
        if self.section=='Lyrics':
            self.draw_lyrics(top,bottom,left,right)
        else:
            if self.section=='Queue': self.rows=self.player.queue.items
            if self.section=='History': self.rows=self.player.history
            self.index=max(0,min(self.index,len(self.rows)-1))
            available=max(0,bottom-top)
            start=max(0,min(self.index-available//2,len(self.rows)-available))
            self.list_start=start
            width=max(1,text_right-left)
            if not self.rows:
                empty={'Search':'Search music','Queue':'Your queue is empty','Downloads':'No saved songs','Playlists':'No playlists found'}
                if top<bottom: self.put(top,empty.get(self.section,'Nothing here yet'),accent,left)
                if top+2<bottom: self.button(top+2,left,'/ Search music',self.search)
                if top+4<bottom: self.put(top+4,'Use ↑↓ to choose, then Enter to play.',curses.A_DIM,left)
            for row,entry in enumerate(self.rows[start:start+available],top):
                index=start+row-top
                marker='*' if index in self.marked else '>' if item and entry.get('id') and entry.get('id')==item.get('id') else ' '
                show_duration=width>=48
                title_width=max(8,int(width*.56));artist_width=max(0,width-title_width-(9 if show_duration else 2))
                text=marker+' '+rendering.pad_text(entry['title'],title_width-2)+'  '+rendering.pad_text(entry['artist'],artist_width)
                if show_duration: text+=' '+(stamp(entry['duration']) if entry.get('duration') else '')
                self.put(row,rendering.pad_text(text,width),self.menu_selection() if index==self.index else 0,left)
        if panel:
            self.put(panel[0]-1,'─'*(right-left),curses.A_DIM,left)
            self.put(panel[0]-1,' VISUALIZER ',curses.A_DIM,left+2)
            try:
                window=self.screen.derwin(panel[1]+1,right-left,panel[0],left)
                visualizer.draw(window,self.visuals,self.settings,(0,panel[1]))
            except curses.error: pass
        self.frame(dock,1,4,w-2,'PLAYER')
        title=(item['title']+' · '+item['artist']) if item else 'Nothing playing'
        self.put(dock+1,rendering.clip_text(title,w-5),curses.A_BOLD,3)
        message=self.player.message if self.player.loading else self.notice or (self.player.message if not item or self.player.message!=item['title'] else '')
        self.draw_progress(dock+2,state,accent)
        self.button(dock+4,2,self.settings['key_previous']+' Prev',self.player.previous)
        self.button(dock+4,11,'Space '+('Pause' if state['status']=='Playing' else 'Play'),self.player.pause)
        self.button(dock+4,25,self.settings['key_next']+' Next',self.player.next)
        volume_x=max(35,w-17)
        self.button(dock+4,volume_x,'−',lambda:self.player.volume(self.settings['volume']-5))
        self.put(dock+4,f"{state['volume']}%",0,volume_x+3)
        self.button(dock+4,volume_x+9,'+',lambda:self.player.volume(self.settings['volume']+5))
        if message or self.settings['show_hints']:
            hint='Enter play · '+self.settings['key_enqueue']+' queue · Tab library · / search · q quit'
            if self.focus=='navigation': hint='LIBRARY: ↑↓ choose · Enter open · Tab songs'
            self.put(3+tab_rows,rendering.clip_text(hint if self.focus=='navigation' else message or hint,w-4),curses.A_DIM)
        if present: self.screen.refresh()

    def draw_progress(self,row,state,accent):
        _,w=self.screen.getmaxyx()
        duration=state['duration'];position=state['position']
        columns=max(8,w-21)
        fraction=min(1,max(0,position/max(1,duration)))
        self.put(row,stamp(position),curses.A_DIM)
        self.put(row,rendering.progress_bar(fraction,columns,self.settings['progress_style']),accent,9)
        self.put(row,stamp(duration),curses.A_DIM,w-9)
        self.seek_row=row
        self.hits.append((row,9,columns,lambda x:self.player.seek((x-9)/columns*duration,absolute=True),True))

    def draw_cinema(self,state,accent):
        h,w=self.screen.getmaxyx();item=state['track']
        self.button(1,2,'1 Browse',lambda:self.activate_tab(1),curses.A_DIM)
        self.button(1,14,'F7 Layout',self.layout_editor,curses.A_DIM)
        self.button(1,26,'F8 Updates',self.updates_menu,curses.A_DIM)
        self.put(1,'CINEMA',curses.A_DIM,w-10)
        self.panel_controls(2)
        self.put(3,self.notice if getattr(self,'job',None) else '/ Search · '+self.settings['key_next']+' Next · '+self.settings['key_restart']+' Restart · F8 Updates',curses.A_DIM)
        if self.settings['dock_cinema']:
            self.draw_workspace(state,4,h-3,accent)
            self.put(h-2,'Drag headings · Tab focus · F7 layout · Esc browse',curses.A_DIM)
            return
        center=4 if self.settings['cinema_lyrics'] else max(4,h//3)
        def centered(row,text,attr):
            text=rendering.clip_text(text,w-8)
            cells=sum(rendering.width(c) for c in text)
            self.put(row,text,attr,max(2,(w-cells)//2))
        centered(center,item['title'] if item else 'Nothing playing',accent)
        centered(center+2,item['artist'] if item else 'Press / to search for music',curses.A_BOLD)
        if item and item.get('album'): centered(center+3,item['album'],curses.A_DIM)
        if state['status']=='Paused': centered(center+4,'Paused',curses.A_DIM)
        self.content_bounds=(0,0,0,0)
        panel=None
        if self.settings['cinema_visualizer'] and h-center>=12:
            available=h-center-10
            height=min(self.settings['viz_height'],max(1,available//3) if self.settings['cinema_lyrics'] else available)
            panel=(h-5-height,height)
        lyric_bottom=panel[0]-1 if panel else h-5
        if self.settings['cinema_lyrics']: self.draw_lyrics(center+5,lyric_bottom,4,w-4)
        self.visuals.configure(self.audio_config(bool(panel and state['status']=='Playing')))
        if panel: visualizer.draw(self.screen,self.visuals,self.settings,panel)
        self.draw_progress(h-4,state,accent)
        centered(h-2,'Esc browse · Space pause · +/- volume · q quit',curses.A_DIM)

    def mark_selected(self):
        if self.rows:
            if self.index in self.marked: self.marked.remove(self.index)
            else: self.marked.add(self.index)

    def button(self,y,x,text,action,attr=0):
        self.put(y,text,attr or (curses.color_pair(1) if curses.has_colors() else 0),x)
        self.hits.append((y,x,sum(rendering.width(c) for c in rendering.clip_text(text,self.screen.getmaxyx()[1]-x-1)),action))

    def scroll_at(self,x,y,delta):
        panel=None
        if self.workspace_enabled():
            panel=next((name for name,(py,px,h,w) in self.workspace_rects.items()
                        if py<=y<py+h and px<=x<px+w),None)
        elif self.settings['app_layout'] not in ('compact','cinema') and self.screen.getmaxyx()[1]>=80 and 1<=x<=20 and 4<=y<self.screen.getmaxyx()[0]-6:
            panel='library'
        if panel=='library':
            self.focus='navigation';self.workspace_focus='library'
            self.nav_index=max(0,min(len(self.QUICK_SECTIONS)-1,self.nav_index+delta))
        elif panel=='queue':
            self.workspace_queue_index=max(0,min(len(self.player.queue.items)-1,getattr(self,'workspace_queue_index',0)+delta))
        elif panel=='songs' or (not self.workspace_enabled() and self.content_bounds[0]<=y<self.content_bounds[1]):
            self.index=max(0,min(len(self.rows)-1,self.index+delta))

    def focus_library(self):
        if self.screen.getmaxyx()[1]<80 or self.settings['app_layout'] in ('compact','cinema'):
            self.navigate()
            return
        self.focus='navigation' if self.focus=='songs' else 'songs'
        if self.focus=='navigation' and self.section in self.QUICK_SECTIONS:
            self.nav_index=self.QUICK_SECTIONS.index(self.section)

    def run(self):
        try:
            while self.running:
                self.poll(); self.draw()
                key=self.key()
                try:
                    if key in ('q',curses.KEY_F10,'\x03'):
                        if not self.settings['confirm_quit'] or self.confirm('Quit tmusic?'): self.running=False
                    elif self.workspace_key(key): pass
                    elif key=='\t': self.focus_library()
                    elif key in ('\x0b',curses.KEY_F5): self.navigate()
                    elif key==curses.KEY_F6: self.view_menu()
                    elif key==curses.KEY_F7: self.layout_editor()
                    elif key==curses.KEY_F8: self.updates_menu()
                    elif key==self.settings['key_enqueue']: self.enqueue_selected()
                    elif key==self.settings['key_play_next']: self.enqueue_selected(next=True)
                    elif key==self.settings['key_restart']: self.player.seek(0,absolute=True)
                    elif key=='\x1b':
                        if self.settings['app_layout']=='cinema': self.activate_tab(1)
                        else: self.go_back()
                    elif isinstance(key,str) and key in '123456': self.activate_tab(int(key))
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
                    elif key in (self.settings['key_next'],'>'): self.player.next()
                    elif key in (self.settings['key_previous'],'<'): self.player.previous()
                    elif key==self.settings['key_queue']: self.goto('Queue')
                    elif key==self.settings['key_lyrics']: self.toggle_panel('lyrics')
                    elif key==self.settings['key_visualizer']: self.toggle_panel('visualizer')
                    elif key=='c':
                        self.apply_settings({'app_layout':'library' if self.settings['app_layout']=='cinema' else 'cinema'})
                    elif key=='d': self.download_menu()
                    elif key in ('x',curses.KEY_IC): self.mark_selected()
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
                        if self.workspace_mouse(mx,my,state): continue
                        if state & curses.BUTTON4_PRESSED: self.scroll_at(mx,my,-3)
                        elif state & getattr(curses,'BUTTON5_PRESSED',0): self.scroll_at(mx,my,3)
                        elif state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED):
                            hit=next((hit for hit in self.hits if hit[0]==my and hit[1]<=mx<hit[1]+hit[2]),None)
                            if hit:
                                if len(hit)>4 and hit[4]: hit[3](mx)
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
                    self.message('Could not finish',self.notice)
        finally:
            self.visuals.close()


def run(player,integrations):
    curses.wrapper(lambda screen:UI(screen,player,integrations).run())
