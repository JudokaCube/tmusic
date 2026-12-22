"""Dockable workspace panels and their interactive editor."""
import curses
from . import config, docking, rendering, visualizer


class Workspace:
    def workspace_key_name(self):
        return 'dock_cinema' if self.settings['app_layout']=='cinema' else 'dock_browse'

    def workspace_tree(self):
        h,w=self.screen.getmaxyx()
        cinema=self.settings['app_layout']=='cinema'
        tree=self.settings[self.workspace_key_name()]
        if not cinema and self.section in ('Lyrics','Queue','Downloads') and 'songs' not in docking.leaves(tree):
            tree={}
        if not tree:
            tree=docking.standard(cinema,w,h-7,self.settings[self.panel_key('lyrics')],self.settings[self.panel_key('visualizer')])
            if not cinema and self.section=='Lyrics': tree=docking.split('vertical','lyrics','player',80)
        for panel in ('lyrics','visualizer'):
            if not self.settings[self.panel_key(panel)] and not (panel=='lyrics' and self.section=='Lyrics' and not cinema):
                tree=docking.remove(tree,panel)
        return tree

    def layout_editor(self, key=None, selected=None):
        from .layout_editor import Editor
        Editor(self,key or self.workspace_key_name(),selected).run()

    def save_workspace(self,key,tree,enable=False):
        changes={key:tree}
        cinema=key=='dock_cinema'
        for panel in ('lyrics','visualizer'):
            setting='cinema_'+panel if cinema else 'inline_lyrics' if panel=='lyrics' else panel
            if enable: changes[setting]=panel in docking.leaves(tree)
            elif not tree: changes[setting]=config.DEFAULTS[setting]
        self.apply_settings(changes)

    def workspace_key(self,key):
        panels=[p for p in getattr(self,'workspace_rects',{}) if p in ('songs','library','queue') or (p=='lyrics' and self.section=='Lyrics')]
        if not panels: return False
        focus=getattr(self,'workspace_focus','songs')
        if focus not in panels: focus=panels[0]
        if key in ('\t',curses.KEY_BTAB):
            self.workspace_focus=panels[(panels.index(focus)+(-1 if key==curses.KEY_BTAB else 1))%len(panels)]
            self.focus='navigation' if self.workspace_focus=='library' else 'songs'
            if self.focus=='navigation' and self.section in self.QUICK_SECTIONS: self.nav_index=self.QUICK_SECTIONS.index(self.section)
            return True
        if focus=='library': return False
        if focus in ('songs','lyrics'): return False
        if focus=='queue' and key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE,curses.KEY_HOME,curses.KEY_END):
            count=len(self.player.queue.items)
            delta={curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-10,curses.KEY_NPAGE:10,curses.KEY_HOME:-count,curses.KEY_END:count}[key]
            self.workspace_queue_index=max(0,min(count-1,getattr(self,'workspace_queue_index',0)+delta))
            return True
        if focus=='queue' and key in ('\n','\r',curses.KEY_ENTER):
            if self.player.queue.items: self.player.play(getattr(self,'workspace_queue_index',0))
            return True
        return key in (curses.KEY_UP,curses.KEY_DOWN,'\n','\r',curses.KEY_ENTER)

    def workspace_mouse(self,x,y,state):
        rects=getattr(self,'workspace_rects',{})
        target=next((name for name,(py,px,h,w) in rects.items() if py<=y<py+h and px<=x<px+w),None)
        if state & curses.BUTTON1_PRESSED and target and y==getattr(self,'workspace_headings',{}).get(target):
            self.workspace_drag=target
            self.workspace_focus=target
            self.focus='navigation' if target=='library' else 'songs'
            return True
        if state & curses.BUTTON1_RELEASED:
            source=getattr(self,'workspace_drag',None)
            self.workspace_drag=None
            if source and target and source!=target:
                py,px,h,w=rects[target]
                distances={'left':(x-px)/max(1,w),'right':(px+w-1-x)/max(1,w),
                           'above':(y-py)/max(1,h),'below':(py+h-1-y)/max(1,h)}
                side=min(distances,key=distances.get)
                key=self.workspace_key_name()
                self.save_workspace(key,docking.dock(self.workspace_tree(),source,target,side))
            return bool(source)
        return False

    def focus_panel(self,panel):
        self.workspace_focus=panel
        self.focus='navigation' if panel=='library' else 'songs'

    def panel_title(self,panel):
        titles={'library':'LIBRARY','player':'PLAYER','track':'CINEMA' if self.settings['app_layout']=='cinema' else 'Now playing'}
        title=titles.get(panel,docking.PANELS[panel])
        if panel=='songs': title=self.context['title'] if self.context else self.section
        return title

    def draw_workspace(self,state,top,bottom,accent):
        root=self.screen
        _,width=root.getmaxyx()
        rects=docking.rectangles(self.workspace_tree(),top,1,max(0,bottom-top),width-2)
        self.workspace_rects=rects
        self.workspace_headings={}
        if getattr(self,'workspace_focus','songs') not in rects:
            self.workspace_focus='songs' if 'songs' in rects else next(iter(rects),'songs')
        self.focus='navigation' if getattr(self,'workspace_focus','songs')=='library' else 'songs'
        active=rects.get('visualizer')
        self.visuals.configure(self.audio_config(bool(active and active[2]>=2 and active[3]>=6 and state['status']=='Playing')))
        for panel,(y,x,height,columns) in rects.items():
            if columns<3: continue
            title=self.panel_title(panel)
            focused=getattr(self,'workspace_focus','songs')==panel
            if panel=='songs' and self.rows: title+='  '+str(len(self.rows))
            elif panel=='queue': title+='  '+str(len(self.player.queue.items))
            framed=height>=4 and columns>=16
            if framed:
                self.workspace_headings[panel]=y
                self.frame(y,x,height,columns,title,focused=focused)
                self.hits.append((y,x,columns,lambda p=panel:self.focus_panel(p)))
                py,px,ph,pw=y+1,x+1,height-2,columns-2
            else:
                heading=1 if height>=3 else 0
                if heading:
                    self.workspace_headings[panel]=y
                    self.put(y,rendering.clip_text(title,columns),accent,x)
                    self.hits.append((y,x,columns,lambda p=panel:self.focus_panel(p)))
                py,px,ph,pw=y+heading,x,height-heading,columns
            if ph<1: continue
            original_hits=self.hits
            self.hits=[]
            previous_seek=self.seek_row;self.seek_row=-1
            try:
                self.screen=root.derwin(ph+3,pw,py,px)
                self.draw_workspace_panel(panel,state,ph,pw,accent)
                for hit in self.hits:
                    row,column,length,action=hit[:4]
                    if row>=ph: continue
                    if len(hit)>4 and hit[4]:
                        original_hits.append((py+row,px+column,min(length,pw-column),lambda mx,a=action,offset=px:a(mx-offset),True))
                    else: original_hits.append((py+row,px+column,min(length,pw-column),action))
                self.seek_row=py+self.seek_row if self.seek_row>=0 else previous_seek
            finally:
                self.screen=root;self.hits=original_hits
            if panel=='songs': self.content_bounds=(py+getattr(self,'song_header_rows',0),py+ph,px,px+pw)
        if not rects: self.put(top,self.settings['key_arrange']+' Arrange: add a panel.',curses.A_DIM)

    def draw_workspace_panel(self,panel,state,height,width,accent):
        def line(row,text,attr=0):
            if row<height: self.put(row,rendering.clip_text(text,width-1),attr,0)
        def button(row,column,text,action):
            if row<height and column+len(text)<width: self.button(row,column,text,action)
        def progress(row):
            if row>=height: return
            def stamp(seconds):
                seconds=max(0,int(seconds));return f'{seconds//60}:{seconds%60:02}'
            labels=stamp(state['position'])+' / '+stamp(state['duration'])
            columns=max(1,width-len(labels)-3)
            self.put(row,rendering.progress_bar(state['position']/max(1,state['duration']),columns,self.settings['progress_style']),accent,0)
            self.put(row,labels,curses.A_DIM,columns+1)
            self.seek_row=row
            self.hits.append((row,0,columns,lambda x:self.player.seek(max(0,min(1,x/max(1,columns-1)))*state['duration'],absolute=True),True))
        def controls(row):
            labels=[(('Space' if self.settings['key_play_pause']==' ' else self.settings['key_play_pause'])+(' Pause' if state['status']=='Playing' else ' Play'),self.player.pause),
                    (self.settings['key_previous']+' Prev',self.player.previous),(self.settings['key_next']+' Next',self.player.next),
                    (self.settings['key_volume_down']+' Vol',lambda:self.player.volume(self.settings['volume']-5)),
                    (self.settings['key_volume_up']+' '+str(state['volume'])+'%',lambda:self.player.volume(self.settings['volume']+5))]
            labels += [(self.settings['key_repeat']+' Repeat: '+{'off':'Off','all':'Queue','one':'Song'}[self.settings['repeat']],
                        lambda:self.apply_settings({'repeat':{'off':'all','all':'one','one':'off'}[self.settings['repeat']]})),
                       (self.settings['key_shuffle']+' Shuffle: '+('On' if self.settings['shuffle'] else 'Off'),
                        lambda:self.apply_settings({'shuffle':not self.settings['shuffle']})),
                       (self.settings['key_autoplay']+' Radio: '+('On' if self.settings['autoplay'] else 'Off'),
                        lambda:self.apply_settings({'autoplay':not self.settings['autoplay']}))]
            column=0
            for text,action in labels:
                length=sum(rendering.width(c) for c in text)
                if column+length>=width: row+=1;column=0
                button(row,column,text,action);column+=length+2
        item=state['track']
        if panel=='songs': self.song_header_rows=0
        if panel=='lyrics': self.draw_lyrics(0,height,0,width-1)
        elif panel=='visualizer': visualizer.draw(self.screen,self.visuals,self.settings,(0,height))
        elif panel=='player':
            title=(item['title']+' · '+item['artist']) if item else 'Nothing playing — '+self.settings['key_search']+' search'
            status=state['status']
            if width>=60:
                line(0,rendering.pad_text(title,width-len(status)-4)+'   '+status,accent)
            else: line(0,title,accent)
            progress(1);controls(2)
        elif panel=='track':
            line(0,item['title'] if item else 'Nothing playing',accent)
            line(1,item['artist'] if item else self.settings['key_search']+' Search music')
            line(2,item.get('album','') if item else '',curses.A_DIM)
            line(3,state['status'],curses.A_DIM)
        elif panel=='progress': progress(0)
        elif panel=='controls': controls(0)
        elif panel=='library':
            sections=self.QUICK_SECTIONS
            selected=self.nav_index if self.focus=='navigation' else sections.index(self.section) if self.section in sections else 0
            start=max(0,min(selected-height+1,len(sections)-height))
            for row,section in enumerate(sections[start:start+height]):
                key={'Search':self.settings['key_search'],'Cinema':self.settings['key_cinema_view'],'Queue':self.settings['key_queue_view'],'Downloads':self.settings['key_downloads_view'],'Settings':self.settings['key_settings_view'],'Lyrics':self.settings['key_lyrics_view']}.get(section,' ')
                self.button(row,0,rendering.pad_text(key+' '+section,width-1),lambda name=section:self.goto(name),
                            self.menu_selection() if self.focus=='navigation' and self.nav_index==start+row else accent if section==self.section else 0)
        elif panel=='downloads':
            jobs=self.player.downloads.snapshot()
            for row,job in enumerate(jobs[-height:]): line(row,job['title']+' · '+job['state'])
            if not jobs: line(0,'No downloads · '+self.settings['key_download']+' options',curses.A_DIM)
        elif panel in ('songs','queue'):
            if panel=='songs' and self.section=='Lyrics': self.draw_lyrics(0,height,0,width-1);return
            if panel=='songs':
                if self.section=='Queue': self.rows=self.player.queue.items
                if self.section=='History': self.rows=self.player.history
                rows=self.rows;self.index=max(0,min(self.index,len(rows)-1));index=self.index
            else:
                rows=self.player.queue.items
                index=max(0,min(getattr(self,'workspace_queue_index',0),len(rows)-1));self.workspace_queue_index=index
            # Wide panels use columns; small panels keep the compact song list.
            table=width>=48 and height>=4
            offset=1 if table else 0
            capacity=max(1,height-offset)
            number_width=max(3,len(str(len(rows)))+1)
            artist_width=max(12,(width-1)//4)
            album_width=(width-1)//5 if width>=92 else 0
            title_width=width-1-number_width-artist_width-12-(album_width+2 if album_width else 0)
            def columns(number,title,artist,album,time):
                values=[rendering.pad_text(number,number_width),rendering.pad_text(title,title_width),
                        rendering.pad_text(artist,artist_width)]
                if album_width: values.append(rendering.pad_text(album,album_width))
                return '  '.join(values)+'  '+time.rjust(6)
            if table: line(0,columns('#','Title','Artist','Album','Time'),curses.A_DIM)
            start=max(0,min(index-capacity//2,len(rows)-capacity))
            if panel=='songs':
                self.list_start=start
                self.song_header_rows=offset
            focused=getattr(self,'workspace_focus','songs')==panel
            for row,entry in enumerate(rows[start:start+capacity],offset):
                i=start+row-offset
                playing=bool(item and ((entry.get('id') and entry.get('id')==item.get('id')) or
                                      (entry.get('path') and entry.get('path')==item.get('path'))))
                marker='*' if panel=='songs' and i in self.marked else '>' if playing else ''
                if table:
                    seconds=int(entry.get('duration') or 0)
                    duration=f'{seconds//60}:{seconds%60:02}' if seconds else '—'
                    text=columns(marker or str(i+1),entry['title'],entry['artist'],entry.get('album',''),duration)
                else: text=(marker or ' ')+' '+entry['title']+' · '+entry['artist']
                action=(lambda n=i:self.workspace_select_queue(n)) if panel=='queue' else (lambda n=i:self.workspace_select_song(n))
                attr=self.menu_selection() if i==index and focused else accent if playing else curses.A_NORMAL
                self.button(row,0,rendering.pad_text(text,width-1),action,attr)
            if not rows:
                title='Queue is empty' if panel=='queue' or self.section=='Queue' else 'No songs here yet'
                line(offset,title,accent)
                line(offset+2,self.settings['key_search']+' Search music',curses.A_DIM)
                if panel=='queue' or self.section=='Queue': line(offset+3,self.settings['key_enqueue']+' adds the selected song to your queue',curses.A_DIM)

    def workspace_select_song(self,index):
        self.workspace_focus='songs';self.focus='songs'
        self.index=index
        self.open_selected()

    def workspace_select_queue(self,index):
        self.workspace_focus='queue';self.focus='songs'
        self.workspace_queue_index=index
        self.player.play(index)
