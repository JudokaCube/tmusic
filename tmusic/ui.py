"""Arrow-key terminal interface with searchable, categorized settings."""
import copy
import curses
import io
import json
from pathlib import Path
import time
import webbrowser

import requests
from . import config, rendering, visualizer, lyrics, diagnostics, updates, settings_catalog
from .workspace import Workspace
from .scrobbling_ui import ScrobblingUI


def label(key):
    if key in settings_catalog.LABELS: return settings_catalog.LABELS[key]
    names={'app_layout':'Screen layout','dock_browse':'Browse panel layout','dock_cinema':'Cinema panel layout','inline_lyrics':'Browse lyrics','cinema_lyrics':'Cinema lyrics','cinema_visualizer':'Cinema visualizer','oauth_client_id':'Google OAuth client ID','oauth_client_secret':'Google OAuth client secret','discord_client_id':'Custom Discord application','viz_source':'Audio capture source','viz_backend':'Audio capture method','fps':'Refresh rate','offset':'Lyric timing','cache_mb':'Cache size (MB)'}
    if key in names: return names[key]
    if key.startswith('key_'): return key[4:].replace('_',' ').capitalize()+' shortcut'
    return key.removeprefix('viz_').removeprefix('key_').replace('_',' ').capitalize()

HELP = {
    'bar_display':'Icon is the default. Text and Both show song information. Hover reveals it on Noctalia; Waybar shows both.',
    'bar_icon':'Noctalia glyph name, such as music, headphones or player-play.',
    'bar_symbol':'Waybar icon character. Noctalia uses the separate named icon.',
    'bar_right':'Menu opens Show, Pause/Continue, Next, Previous, Restart, Stop, Settings and Quit. Re-export Waybar after changing this action.',
    'session_reconnect':'Keep browser login fresh automatically. Google may still require sign-in if you revoke access or change your account.',
    'menu_border':'Frame style for menus and dialogs.',
    'menu_highlight':'Use the theme colour, reverse video or bold for the selected row.',
    'menu_marker':'Symbol beside the selected menu item.',
    'menu_width':'Preferred popup width. Menus always fit the terminal.',
    'menu_counts':'Show your position and the number of matching items.',
    'discord_client_id':'Optional public application ID. Leave the default to use tmusic. Never enter a bot token.',
    'check_updates':'Check the official GitHub repository at startup, at most once per day. F8 checks or installs manually.',
    'discord_idle':'Show customizable activity while stopped or when paused track activity is hidden.',
    'discord_idle_name':'Application name used in idle Discord activity.',
    'discord_idle_details':'Idle text. Supports {view}, {queue_length}, {queue_remaining}, {session_minutes} and {status}.',
    'discord_idle_state':'Idle second line; supports the same placeholders as activity text.',
    'discord_idle_context':'Use separate idle text while searching, offline or in Cinema.',
    'discord_button1_url':'HTTP(S) link or {track_url}. Placeholders in links are URL-encoded. Blank hides the button.',
    'discord_button2_url':'Second custom HTTP(S) link. Discord shows at most two buttons, including the default song link.',
    'discord_buttons_idle':'Show custom buttons while idle. Track-specific links stay hidden.',
    'discord_details':'Supports {title}, {artist}, {album}, {status}, {view}, {queue_length}, {queue_remaining}, {session_minutes}, {elapsed}, {duration}.',
    'discord_state':'Supports the same placeholders as Discord details.',
    'discord':'Share your listening activity with the Discord desktop app. Off by default.',
    'browser':'Browser whose YouTube login will be imported when you choose Connect signed-in browser.',
    'browser_profile':'Optional browser profile name or path. Leave blank to use its default profile.',
    'account':'Named local account slot. Changing this switches the active YouTube account.',
    'oauth_client_id':'Optional Google TV/limited-input OAuth client ID. Browser-session login needs no client ID.',
    'oauth_client_secret':'Optional Google OAuth client secret. Stored in your private settings file.',
    'crossfade':'Seconds of overlap between tracks. Zero uses mpv gapless playback.',
    'viz_backend':'Capture only the player audio through PulseAudio or PipeWire-Pulse.',
    'visualizer':'Show the audio spectrum in Browse. Use F7 to move or resize the panel.',
    'cinema_visualizer':'Show the audio spectrum in Cinema. Use F7 there to move or resize it.',
    'cache':'Keep lyrics locally to reduce requests.',
    'audio_device':'Choose speakers or headphones under Playback & sound, or search for output.',
    'lastfm_api_key':'Your own Last.fm API key. New keys require Pro; existing keys can scrobble free.',
    'listenbrainz':'Built-in ListenBrainz submissions. Connect your free user token first; paused when an external scrobbler is selected.',
    'lastfm':'Built-in Last.fm submissions. Paused when an external scrobbler is selected.',
    'scrobbler_autostart':'Open the selected external scrobbler when tmusic starts. Never installs anything at startup.',
    'mpris':'Desktop playback information and media controls. Required and kept on for external scrobblers.',
    'offset':'Lyric timing adjustment in seconds. Positive values show lyrics earlier.',
    'sleep_minutes':'Pause playback after this many minutes. Saving settings restarts the timer.',
}


class UI(Workspace, ScrobblingUI):
    SECTIONS = ['Search','Home','Charts','Liked songs','Library songs','Albums','Artists',
                'Playlists','Queue','Downloads','History','Local music','Lyrics','Download activity','Settings','Help','Quit']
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
        if hasattr(self,'check_terminal'): self.check_terminal()
        if not self.running: return '\x1b'
        try:
            key=self.screen.get_wch()
            if key=='\x1b':
                self.screen.timeout(10)
                try:
                    follow=self.screen.get_wch()
                    if isinstance(follow,str) and follow.isprintable(): key=('alt',follow)
                    else: curses.unget_wch(follow)
                except curses.error: pass
                finally: self.screen.timeout(max(16,int(1000/self.settings['fps'])))
            if key == '\x03': self.running=False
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

    def accounts(self,choice=None):
        if choice is None: return self.settings_page('Accounts & integrations')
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
                self.use_builtin_scrobbling('Connected to ListenBrainz')
        elif choice==6:
            credentials={}
            for key, title in [('lastfm_api_key','Your Last.fm API key'),('lastfm_api_secret','Your Last.fm API secret')]:
                if not self.settings[key]:
                    value=self.prompt(title,secret=True)
                    if not value: return
                    credentials[key]=value.strip()
            if credentials: self.apply_settings(credentials)
            def started(token):
                self.lastfm_token = token
                self.notice = 'Authorize in your browser, then choose Finish Last.fm connection'
            self.background(self.integrations.scrobbler.start_lastfm,started)
        elif choice==7:
            if not self.lastfm_token: raise ValueError('Choose Connect Last.fm first')
            self.background(lambda:self.integrations.scrobbler.finish_lastfm(self.lastfm_token),self.use_builtin_scrobbling)
        elif choice==8: self.discord_menu()
        elif choice==9: self.settings_menu()
        elif choice==10:
            scrobbler=self.integrations.scrobbler
            lines=[name+': '+(scrobbler.messages.get(name,'Enabled; waiting for a song') if self.settings[key] else 'Off')
                   for name,key in [('Last.fm','lastfm'),('ListenBrainz','listenbrainz')]]
            if self.settings['external_scrobbler']!='none':
                lines=['Built-in submissions paused while using an external scrobbler', self.integrations.external.message]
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
            self.put(y+5,'e enable/disable · t test · s options · Esc back',0,4)
            self.put(y+7,'Check your full Discord profile, not the account menu.',curses.A_DIM,4)
            self.put(y+8,'Discord: Settings → Activity Privacy → share activity.',curses.A_DIM,4)
            self.put(y+9,'Vesktop: enable arRPC. Custom text is in tmusic Settings.',curses.A_DIM,4)
            self.screen.refresh()
            key=self.key()
            if key=='\x1b': return
            if key=='e': self.apply_settings({'discord':not self.settings['discord']})
            if key=='s': self.settings_page('Discord')
            if key=='t':
                self.apply_settings({'discord':True})
                self.integrations.discord.preview()

    def selected(self):
        if getattr(self,'workspace_focus','songs')=='queue':
            items=self.player.queue.items
            index=getattr(self,'workspace_queue_index',0)
            return items[index] if 0<=index<len(items) else None
        return self.rows[self.index] if self.rows and 0<=self.index<len(self.rows) else self.player.playing_item

    def open_selected(self):
        item = self.selected()
        if not item: return
        if getattr(self,'workspace_focus','songs')=='queue': self.player.play(self.workspace_queue_index)
        elif self.section=='Queue': self.player.play(self.index)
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
            with self.player.lock:
                self.player.queue.add(items,next=next)
                self.player.invalidate()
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

    def actions(self, action=None):
        item = copy.deepcopy(self.selected())
        queue_panel=getattr(self,'workspace_focus','songs')=='queue'
        queue_index=getattr(self,'workspace_queue_index',0) if queue_panel else self.index
        actions = ['Play / open','Play next','Add to queue','Start radio','Related music','Like','Remove like','Save to library',
            'Remove from library','Follow artist','Unfollow artist','Add to playlist','Create playlist',
            'Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist',
            'Move down in this playlist','Move up in queue','Move down in queue','Remove from queue',
            'Clear queue','Save queue as YouTube playlist','Export queue','Import queue','Retry lyrics',
            'Load lyric file','Translate lyrics','Clear listening history','Clear cache','Shuffle','Repeat',
            'Sleep timer','Search filter','Downloads','Mark / unmark song','Account & integrations','Settings','Quit']
        if not self.service.connected():
            actions=[a for a in actions if a not in ('Like','Remove like','Save to library','Remove from library','Follow artist','Unfollow artist','Add to playlist','Create playlist','Rename playlist','Delete playlist','Remove from this playlist','Move up in this playlist','Move down in this playlist','Save queue as YouTube playlist')]
        if self.section!='Queue' and not queue_panel: actions=[a for a in actions if a not in ('Move up in queue','Move down in queue','Remove from queue')]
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
        if action is None: action=self.action_menu(actions,groups,item)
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
            pending=getattr(self,'playlist_edit',None)
            if pending is not None and not pending.done(): raise ValueError('The previous playlist edit is still saving. Please wait a moment.')
            ident = self.playlist_id(self.context)
            if action.startswith('Remove'):
                if self.confirm('Remove '+item['title']+' from this playlist?'):
                    context=self.context
                    row_id=item['raw']['setVideoId']
                    def removed(_):
                        if self.context is context:
                            self.rows[:]=[row for row in self.rows if row.get('raw',{}).get('setVideoId')!=row_id]
                            self.index=min(self.index,max(0,len(self.rows)-1))
                    self.background(lambda:self.service.call('remove_playlist_items',ident,[item['raw']]),removed)
                    self.playlist_edit=self.job[0]
            else:
                target = self.index-1 if 'up' in action else self.index+2
                if target<0 or target>len(self.rows): return
                move = (item['raw']['setVideoId'],self.rows[target]['raw']['setVideoId']) if target<len(self.rows) else item['raw']['setVideoId']
                context=self.context
                source_index=self.index
                destination=source_index+(-1 if 'up' in action else 1)
                def moved(_):
                    if self.context is context:
                        found=next((i for i,row in enumerate(self.rows) if row.get('raw',{}).get('setVideoId')==item['raw']['setVideoId']),None)
                        if found is not None:
                            self.rows.insert(destination,self.rows.pop(found));self.index=destination
                self.background(lambda:self.service.call('edit_playlist',ident,moveItem=move),moved)
                self.playlist_edit=self.job[0]
        elif action in ('Move up in queue','Move down in queue','Remove from queue'):
            if self.section!='Queue' and not queue_panel: raise ValueError('Open the queue first')
            with self.player.lock:
                self.player.invalidate()
                if action=='Remove from queue':
                    if queue_index==self.player.queue.index: self.player.stop()
                    self.player.queue.remove(queue_index)
                else:
                    target = queue_index+(-1 if 'up' in action else 1)
                    self.player.queue.move(queue_index,target)
                    if queue_panel: self.workspace_queue_index=max(0,min(len(self.player.queue.items)-1,target))
                    else: self.index=max(0,min(len(self.player.queue.items)-1,target))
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
                with self.player.lock:
                    self.player.queue.add(data)
                    self.player.invalidate()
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
        from .keybindings import name
        def key(action): return name(self.settings['key_'+action])
        pages={
            'Start playing music': f"Press {key('search')} to search. Type a song or artist and press Enter. Choose a result with the arrows, then {key('open')} to play it. Albums and playlists open their songs.",
            'Pause, skip and change volume': f"{key('play_pause')} pauses or resumes. {key('volume_up')} raises the volume; {key('volume_down')} lowers it. {key('next')} skips, {key('previous')} goes back and {key('restart')} restarts. These controls are also clickable in the player strip.",
            'Build and edit your queue': f"Select a song and press {key('enqueue')} to queue it, or {key('play_next')} to play it next. Open the queue with {key('queue')}. Use {key('remove')} to remove a song and {key('move_up')} / {key('move_down')} to reorder it. {key('repeat')} cycles no repeat, queue repeat and song repeat. {key('shuffle')} toggles shuffle; {key('autoplay')} adds radio after the queue ends.",
            'Find a feature': f"{key('navigate')} opens the main menu. {key('actions')} opens song options. Menus support typing to filter, arrows to choose, Enter to select and Esc to go back. {key('panel')} switches between visible panels; the focused panel has a highlighted border.",
            'Change the view': f"{key('browse')} opens Browse; {key('cinema_view')} opens Cinema. {key('lyrics')} toggles lyrics and {key('visualizer')} toggles the visualizer. Browse and Cinema remember their own panels. {key('layouts')} opens saved profiles and restores the default layout.",
            'Arrange panels': f"Press {key('arrange')} for the layout editor. Select a panel by clicking it or pressing its number. Arrows move it, +/- resize it and u undoes. You can also drag it to an edge. Enter saves; Esc cancels.",
            'Save music for offline listening': f"Select a song and press {key('download')}. Choose a song, collection or all shown songs. Use {key('mark')} to select several songs first. Saved songs appear in Downloads.",
            'Connect your Google account': f"Press {key('account')} or choose Sign in. Finish signing in in your browser and keep that window open. Your playlists then appear in tmusic. Search and playback also work without signing in.",
            'Change settings': f"{key('settings')} opens Settings. Type a word such as volume, theme or Discord to search all settings. Left/Right adjusts choices; Enter toggles or edits. Changes save immediately.",
            'Update tmusic': f"{key('updates')} opens Updates. Check GitHub, then install the available update and restart tmusic. Automatic checks and offline behavior are configurable in Settings.",
            'All keyboard shortcuts': '',
        }
        while self.running:
            choice=self.menu('Help — what would you like to do?',list(pages))
            if choice is None: return
            title=list(pages)[choice]
            if title=='All keyboard shortcuts':
                from .keybindings import edit
                edit(self)
            else: self.message(title,pages[title])

    def frame(self,y,x,height,width,title='',focused=None):
        h,w=self.screen.getmaxyx()
        y=max(0,y);x=max(0,x)
        height=min(height,h-y-1);width=min(width,w-x-1)
        if min(height,width)<3: return
        attr=curses.color_pair(1) if curses.has_colors() else curses.A_DIM
        if focused is False: attr=curses.A_DIM
        elif focused: attr|=curses.A_BOLD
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

    def menu(self,title,values,index=0,description=None,search_terms=None,query_state=None,on_search=None):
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
            elif isinstance(key,str) and key.isprintable():
                if on_search: on_search('' if key=='/' else key)
                else: query+=key
        return None

    def setting_value(self, key):
        value=self.settings[key]
        if key=='external_scrobbler': return {'none':'Built-in','pano':'Pano','rescrobbled':'Rescrobbled'}[value]
        if key in ('dock_browse','dock_cinema'): return 'Custom' if value else 'Default'
        if key=='layout_profiles': return str(len(value))+' saved'
        if key in config.SECRETS: return 'Set' if value else 'Not set'
        if isinstance(value,bool): return 'On' if value else 'Off'
        if key=='discord_client_id' and value==config.DEFAULTS[key]: return 'tmusic (default)'
        return 'Space' if value==' ' else str(value) if value!='' else 'Not set'

    def settings_menu(self):
        from .settings_dashboard import SettingsDashboard
        SettingsDashboard(self).run()

    def settings_page(self,page):
        from .settings_dashboard import SettingsDashboard
        SettingsDashboard(self,page=page).run()

    def setting_help(self,key):
        if key in HELP: return HELP[key]
        if isinstance(self.settings[key],bool): return 'Enter turns this '+('off' if self.settings[key] else 'on')+'. Changes save immediately.'
        return 'Enter to choose a value · Esc back · Changes save immediately'

    def settings_search(self,initial=''):
        from .settings_dashboard import SettingsDashboard
        SettingsDashboard(self,query=initial).run()

    def settings_action(self,action):
        try:
            account_actions={'signin':0,'import_browser':1,'oauth':2,'switch_account':3,'disconnect':4,
                             'listenbrainz':5,'lastfm':6,'lastfm_finish':7,'scrobble_status':10}
            if action in account_actions: self.accounts(account_actions[action])
            elif action=='pano': self.setup_pano()
            elif action=='pano_repair': self.connect_pano()
            elif action=='rescrobbled': self.setup_rescrobbled()
            elif action=='external_scrobbler': self.external_scrobbler_menu()
            elif action=='noctalia':
                from .desktop import install_noctalia
                self.background(install_noctalia,lambda text:self.message('Noctalia',text))
            elif action=='waybar':
                from .desktop import export_waybar
                path=self.prompt('Save Waybar module',str(config.ROOT/'waybar.json'))
                if path:
                    export_waybar(path,self.settings)
                    self.message('Waybar','Module saved. Include it in your Waybar config and add custom/tmusic to a module list.')
            elif action=='keyboard':
                from .keybindings import edit
                edit(self)
            elif action=='layouts': self.view_menu()
            elif action=='discord': self.discord_menu()
            elif action=='updates': self.updates_menu()
            elif action=='audio':
                devices=self.player.engine.command('get_property','audio-device-list') or []
                if not devices: self.message('Audio output','No output devices are available. Check your audio service.');return
                current=next((i for i,d in enumerate(devices) if d['name']==self.settings['audio_device']),0)
                pick=self.menu('Settings / Audio output',[d.get('description') or d['name'] for d in devices],current)
                if pick is not None: self.apply_settings({'audio_device':devices[pick]['name']})
            elif action=='presets':
                presets=config.APPEARANCE['presets']|config.APPEARANCE['visualizer_presets']
                pick=self.menu('Settings / Visual presets',list(presets))
                if pick is not None: self.apply_settings(presets[list(presets)[pick]])
            elif action=='backup':
                pick=self.menu('Settings / Backup & restore',['Export settings','Import settings','Reset all settings'])
                if pick==0:
                    path=self.prompt('Export settings to JSON')
                    if path: config.export(path,self.settings)
                elif pick==1:
                    path=self.prompt('Import settings from JSON')
                    if path: self.apply_settings(config.import_settings(path))
                elif pick==2 and self.confirm('Reset all settings, including saved layout profiles?'): self.apply_settings(config.DEFAULTS)
        except Exception as exc:
            self.message('Could not complete setup',str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Check your connection or account and try again.')

    def setting_list(self,title,keys,search=False):
        index=0
        query_state=['']
        while self.running:
            categories={key:path for key,path,_ in settings_catalog.entries()}
            categories.update({key:categories['@'+action] for key,action in settings_catalog.TOOL_KEYS.items()})
            values=[label(k)+'  ·  '+self.setting_value(k)+(('  —  '+categories.get(k,'')) if search else '') for k in keys]
            pick=self.menu(title,values,index,description=lambda i:self.setting_help(keys[i]),
                           search_terms=[k+' '+HELP.get(k,'') for k in keys],query_state=query_state)
            if pick is None: return
            index=pick
            self.edit_value(keys[pick],1)

    def apply_settings(self,changes):
        old=dict(self.settings)
        draft=config.validate(old|changes)
        if any(draft[k]!=old[k] for k in ('lastfm_api_key','lastfm_api_secret')): draft['lastfm']=False
        self.settings.update(draft)
        try:
            sound={'volume','speed','normalize','audio_device','bass','mid','treble'}
            if sound.intersection(changes): self.player.engine.apply(self.settings)
            if {'repeat','shuffle','autoplay','crossfade','quality'}.intersection(changes): self.player.invalidate()
            if 'sleep_minutes' in changes: self.player.apply_sleep()
            config.save(self.settings)
            if {'theme','background','palette','glow','viz_palette','mouse','fps'}.intersection(changes): self.configure()
        except Exception:
            self.settings.clear(); self.settings.update(old)
            raise

    def edit_value(self,key,delta):
        try:
            if key.startswith('key_'):
                from .keybindings import edit
                edit(self,key[4:]);return
            if key=='external_scrobbler': self.external_scrobbler_menu();return
            if key=='account': self.accounts(3);return
            if key=='audio_device': self.settings_action('audio');return
            if key in ('layout_profiles','app_layout','viz_position','viz_height'): self.view_menu();return
            if key in ('dock_browse','dock_cinema'):
                self.layout_editor(key);return
            value=self.settings[key]
            choices=config.CHOICES.get(key)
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
            if not self.settings['confirm_quit'] or self.confirm('Quit tmusic?'): self.quit_fully=True;self.running=False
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
        while self.running:
            options=['Browse','Cinema','Arrange panels (F7)','Save layout profile','Load layout profile','Delete layout profile',
                     'Back to default','Lyrics in this view: '+('On' if self.settings[self.panel_key('lyrics')] else 'Off'),
                     'Visualizer in this view: '+('On' if self.settings[self.panel_key('visualizer')] else 'Off'),'Appearance settings']
            choice=self.menu('Layouts & profiles',options)
            if choice is None: return
            if choice in (0,1): self.activate_tab(choice+1);return
            if choice==2: self.layout_editor();return
            if choice==3:
                name=self.prompt('Profile name')
                if name:
                    from . import layout_profiles
                    profiles=dict(self.settings['layout_profiles'])
                    if name in profiles and not self.confirm('Replace profile '+name+'?'): continue
                    profiles[name]=layout_profiles.capture(self.settings)
                    self.apply_settings({'layout_profiles':profiles})
                    self.notice='Saved layout: '+name
            elif choice in (4,5):
                names=sorted(self.settings['layout_profiles'])
                if not names: self.message('Layout profiles','Save a layout profile first.');continue
                pick=self.menu('Load profile' if choice==4 else 'Delete profile',names)
                if pick is None: continue
                name=names[pick]
                if choice==4:
                    self.apply_settings(self.settings['layout_profiles'][name]);self.notice='Loaded layout: '+name;return
                if self.confirm('Delete profile '+name+'?'):
                    profiles=dict(self.settings['layout_profiles']);del profiles[name]
                    self.apply_settings({'layout_profiles':profiles})
            elif choice==6:
                from . import layout_profiles
                self.apply_settings(layout_profiles.capture(config.DEFAULTS))
                self.notice='Default layout restored';return
            elif choice==7: self.toggle_panel('lyrics')
            elif choice==8: self.toggle_panel('visualizer')
            elif choice==9: self.settings_page('Layout & appearance')

    def playback_menu(self):
        self.settings_page('Playback & sound')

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

    def action_strip(self,row,items,x=2,right=None,gap=3):
        """Place whole actions only; never leave a clipped shortcut label."""
        right=self.screen.getmaxyx()[1]-2 if right is None else right
        for text,action,attr in items:
            length=sum(rendering.width(c) for c in text)
            if x+length>right: continue
            self.button(row,x,text,action,attr)
            x+=length+gap
        return x

    def panel_controls(self, row):
        items=[]
        for panel,key in (('lyrics','key_lyrics'),('visualizer','key_visualizer')):
            enabled=self.settings[self.panel_key(panel)]
            text=f"{self.settings[key]} {panel.title()}: {'On' if enabled else 'Off'}"
            items.append((text,lambda name=panel:self.toggle_panel(name),curses.A_DIM))
        self.action_strip(row,items)

    def audio_config(self, enabled):
        pid=getattr(getattr(self.player.engine,'process',None),'pid',0)
        return dict(self.settings,visualizer=enabled,_viz_pid=pid if isinstance(pid,int) else 0)

    def draw(self,present=True):
        h,w=self.screen.getmaxyx()
        rendering.chrome(self.screen,self.settings)
        self.hits=[];self.content_bounds=(0,0,0,0);self.seek_row=-1;self.workspace_rects={};self.workspace_headings={}
        if h<18 or w<50:
            self.visuals.configure(self.audio_config(False))
            self.put(1,'tmusic — enlarge terminal to 50 × 18')
            self.put(3,self.settings['key_play_pause']+' pause · '+self.settings['key_background']+' background · '+self.settings['key_quit']+' quit')
            if present: self.screen.refresh()
            return
        self.player.ui_view='Cinema' if self.settings['app_layout']=='cinema' else self.section
        accent=curses.color_pair(1)|curses.A_BOLD if curses.has_colors() else curses.A_BOLD
        connected=self.service.connected()
        self.button(1,2,'tmusic',self.navigate,accent)
        help_text=self.settings['key_help']+' Help'
        help_width=sum(rendering.width(c) for c in help_text)
        self.button(1,w-help_width-2,help_text,self.help,curses.A_DIM)
        self.action_strip(1,[
            (self.settings['key_browse']+' Browse',lambda:self.activate_tab(1),accent if self.settings['app_layout']!='cinema' else curses.A_DIM),
            (self.settings['key_cinema_view']+' Cinema',lambda:self.activate_tab(2),accent if self.settings['app_layout']=='cinema' else curses.A_DIM),
            (self.settings['key_navigate']+' Menu',self.navigate,curses.A_DIM),
            (self.settings['key_settings']+' Settings',self.settings_menu,curses.A_DIM),
            (self.settings['key_layouts']+' Layouts',self.view_menu,curses.A_DIM),
            (self.settings['key_account']+(' Account' if connected else ' Sign in'),self.accounts if connected else self.sign_in,curses.A_DIM),
        ],x=10 if w<70 else 11,right=w-help_width-5,gap=2 if w<70 else 3)
        self.panel_controls(2)
        self.draw_workspace(self.player.status(),4,h-3,accent)
        message=self.notice or (self.player.message if self.player.loading else '')
        self.put(h-3,rendering.clip_text(message,w-4),curses.A_DIM)
        if self.settings['show_hints']:
            from .keybindings import decode
            k=self.settings
            if self.focus=='navigation':
                hints=[(k['key_open'],'Open'),(k['key_panel'],'Songs'),(k['key_search'],'Search')]
            else:
                hints=[(k['key_open'],'Play'),(k['key_enqueue'],'Queue'),(k['key_actions'],'Options'),
                       (k['key_panel'],'panel'),(k['key_search'],'Search')]
                if self.section=='Queue' or getattr(self,'workspace_focus','songs')=='queue' or (self.context and self.context.get('kind') in ('playlist','playlists')):
                    hints.insert(3,(k['key_remove'],'Remove'))
            hints += [(k['key_arrange'],'Arrange'),(k['key_background'],'Background')]
            self.action_strip(h-2,[(key+' '+label,lambda name=key:self.dispatch_key(decode(name)),curses.A_DIM)
                                   for key,label in hints if key],gap=3)
        if present: self.screen.refresh()

    def mark_selected(self):
        if self.rows:
            if self.index in self.marked: self.marked.remove(self.index)
            else: self.marked.add(self.index)

    def button(self,y,x,text,action,attr=None,width=None):
        h,w=self.screen.getmaxyx()
        if not (0<=y<h-1 and 0<=x<w-1): return
        available=w-x-1 if width is None else min(width,w-x-1)
        text=rendering.clip_text(text,max(0,available))
        if not text: return
        self.put(y,text,attr if attr is not None else (curses.color_pair(1) if curses.has_colors() else 0),x)
        self.hits.append((y,x,sum(rendering.width(c) for c in text),action))

    def scroll_at(self,x,y,delta):
        panel=next((name for name,(py,px,h,w) in self.workspace_rects.items()
                    if py<=y<py+h and px<=x<px+w),None)
        if panel=='library':
            self.focus='navigation';self.workspace_focus='library'
            self.nav_index=max(0,min(len(self.QUICK_SECTIONS)-1,self.nav_index+delta))
        elif panel=='queue':
            self.workspace_focus='queue';self.focus='songs'
            self.workspace_queue_index=max(0,min(len(self.player.queue.items)-1,getattr(self,'workspace_queue_index',0)+delta))
        elif panel=='songs':
            self.workspace_focus='songs';self.focus='songs'
            self.index=max(0,min(len(self.rows)-1,self.index+delta))
        elif panel=='lyrics' and self.section=='Lyrics': self.index=max(0,self.index+delta)

    def dispatch_key(self,key):
        from .keybindings import action_for, ALIASES
        action=action_for(self.settings,key)
        if not action: return False
        action=ALIASES.get(action,action)
        if action in ('background','quit'):
            full=action=='quit' or self.settings['close_behavior']=='quit'
            if not full or not self.settings['confirm_quit'] or self.confirm('Quit tmusic and stop playback?'):
                self.quit_fully=full;self.running=False
            return True
        if action in ('panel','up','down','page_up','page_down','first','last','open'):
            from .keybindings import SPECIAL, ACTIONS
            original=SPECIAL.get(ACTIONS[action][0],ACTIONS[action][0])
            if self.workspace_key(original): return True
        callbacks={
            'search':self.search,'settings':self.settings_menu,'actions':self.actions,
            'enqueue':self.enqueue_selected,'play_next':lambda:self.enqueue_selected(next=True),
            'restart':lambda:self.player.seek(0,absolute=True),'play_pause':self.player.pause,
            'next':self.player.next,'previous':self.player.previous,'queue':lambda:self.goto('Queue'),
            'lyrics':lambda:self.toggle_panel('lyrics'),'visualizer':lambda:self.toggle_panel('visualizer'),
            'cinema':lambda:self.apply_settings({'app_layout':'library' if self.settings['app_layout']=='cinema' else 'cinema'}),
            'download':self.download_menu,'mark':self.mark_selected,'filter':self.change_filter,
            'discord':self.discord_menu,'account':lambda:self.accounts() if self.service.connected() else self.sign_in(),
            'help':self.help,'layouts':self.view_menu,'arrange':self.layout_editor,'updates':self.updates_menu,
            'navigate':self.navigate,'panel':self.navigate,
            'back':lambda:self.activate_tab(1) if self.settings['app_layout']=='cinema' else self.go_back(),
            'seek_back':lambda:self.player.seek(-self.settings['seek_step']),
            'seek_forward':lambda:self.player.seek(self.settings['seek_step']),
            'volume_up':lambda:self.player.volume(min(100,self.settings['volume']+5)),
            'volume_down':lambda:self.player.volume(max(0,self.settings['volume']-5)),
            'repeat':lambda:self.apply_settings({'repeat':{'off':'all','all':'one','one':'off'}[self.settings['repeat']]}),
            'shuffle':lambda:self.apply_settings({'shuffle':not self.settings['shuffle']}),
            'autoplay':lambda:self.apply_settings({'autoplay':not self.settings['autoplay']}),
        }
        if action in callbacks: callbacks[action]()
        elif action in ('browse','cinema_view','lyrics_view','queue_view','downloads_view','settings_view'):
            self.activate_tab(('browse','cinema_view','lyrics_view','queue_view','downloads_view','settings_view').index(action)+1)
        elif action in ('remove','move_up','move_down'):
            queue=self.section=='Queue' or getattr(self,'workspace_focus','songs')=='queue'
            prefix={'remove':'Remove from','move_up':'Move up in','move_down':'Move down in'}[action]
            self.actions(prefix+(' queue' if queue else ' this playlist'))
        elif action=='open':
            if self.focus=='navigation': self.goto(self.QUICK_SECTIONS[self.nav_index])
            else: self.open_selected()
        elif action in ('up','down') and self.focus=='navigation':
            self.nav_index=(self.nav_index+(-1 if action=='up' else 1))%len(self.QUICK_SECTIONS)
        elif action in ('up','down','page_up','page_down','first','last'):
            delta={'up':-1,'down':1,'page_up':-10,'page_down':10,'first':-len(self.rows),'last':len(self.rows)}[action]
            self.index=max(0,min(len(self.rows)-1,self.index+delta))
        return True

    def run(self):
        try:
            while self.running:
                self.poll(); self.draw()
                key=self.key()
                try:
                    if key=='\x03': self.running=False
                    elif key is not None and self.dispatch_key(key): pass
                    elif key==curses.KEY_BTAB: self.workspace_key(key)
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
