"""Dockable workspace panels and their interactive editor."""
import curses
from . import docking, rendering, visualizer


class Workspace:
    def workspace_key_name(self):
        return 'dock_cinema' if self.settings['app_layout']=='cinema' else 'dock_browse'

    def workspace_enabled(self):
        return bool(self.settings[self.workspace_key_name()] and
                    (self.settings['app_layout']=='cinema' or self.section not in ('Lyrics','Queue','Downloads')))

    def layout_editor(self, key=None, selected=None):
        key=key or self.workspace_key_name()
        while self.running:
            tree=self.settings[key]
            panels=docking.leaves(tree)
            options=['Arrange a panel','Add a panel','Layout presets','Use automatic layout']
            choice=self.menu('Layout · '+('Cinema' if key=='dock_cinema' else 'Browse'),options,
                             description=lambda _: 'Move panels left, right, above or below each other. Changes save immediately.') if selected is None else 0
            if choice is None: return
            if choice==3:
                self.apply_settings({key:{}});return
            if choice==2 or not tree and choice==0:
                names=['Studio','Lyrics above','Cinema']
                pick=self.menu('Choose a starting layout',names)
                if pick is not None:
                    self.save_workspace(key,docking.preset(names[pick]),enable=True)
                continue
            if choice==1:
                available=[p for p in docking.PANELS if p not in panels]
                pick=self.menu('Add panel',[docking.PANELS[p] for p in available])
                if pick is None: continue
                panel=available[pick]
                if not tree:
                    self.save_workspace(key,panel,enable=True);continue
                self.move_panel(key,panel)
                continue
            if selected is None:
                pick=self.menu('Arrange panel',[docking.PANELS[p] for p in panels])
                if pick is None: continue
                panel=panels[pick]
            else: panel=selected;selected=None
            action=self.menu(docking.PANELS[panel],['Move / dock','Resize','Hide panel'])
            if action==0: self.move_panel(key,panel)
            elif action==1:
                if len(panels)==1:
                    self.message('Resize panel','Add another panel to resize against.');continue
                choices=[20,30,40,50,60,70,80]
                pick=self.menu('Panel share of its split',[str(n)+'%' for n in choices],3,
                               description=lambda _: 'Changes width in a side-by-side split, height in a stacked split.')
                if pick is not None: self.apply_settings({key:docking.resize(tree,panel,choices[pick])})
            elif action==2:
                result=docking.remove(tree,panel)
                if result: self.apply_settings({key:result})
                else: self.message('Keep one panel','Add another panel before hiding this one.')

    def save_workspace(self,key,tree,enable=False):
        changes={key:tree}
        cinema=key=='dock_cinema'
        if enable and 'lyrics' in docking.leaves(tree): changes['cinema_lyrics' if cinema else 'inline_lyrics']=True
        if enable and 'visualizer' in docking.leaves(tree): changes['cinema_visualizer' if cinema else 'visualizer']=True
        self.apply_settings(changes)

    def move_panel(self,key,panel):
        tree=self.settings[key]
        targets=[None]+[p for p in docking.leaves(tree) if p!=panel]
        pick=self.menu('Dock '+docking.PANELS[panel]+' relative to', ['Whole workspace']+[docking.PANELS[p] for p in targets[1:]])
        if pick is None: return
        sides=['left','right','above','below']
        side=self.menu('Place panel',['Left of','Right of','Above','Below'])
        if side is not None:
            self.save_workspace(key,docking.dock(tree,panel,targets[pick],sides[side]))
            if panel in ('lyrics','visualizer') and panel not in docking.leaves(tree):
                setting=('cinema_'+panel if key=='dock_cinema' else 'inline_lyrics' if panel=='lyrics' else 'visualizer')
                self.apply_settings({setting:True})

    def workspace_key(self,key):
        if not self.workspace_enabled(): return False
        panels=list(getattr(self,'workspace_rects',{}))
        if not panels: return False
        focus=getattr(self,'workspace_focus','songs')
        if focus not in panels: focus=panels[0]
        if key=='\t':
            self.workspace_focus=panels[(panels.index(focus)+1)%len(panels)]
            self.focus='navigation' if self.workspace_focus=='library' else 'songs'
            return True
        if focus=='library': return False
        if focus=='songs': return False
        if focus=='queue' and key in (curses.KEY_UP,curses.KEY_DOWN):
            count=len(self.player.queue.items)
            self.workspace_queue_index=max(0,min(count-1,getattr(self,'workspace_queue_index',0)+(-1 if key==curses.KEY_UP else 1)))
            return True
        if focus=='queue' and key in ('\n','\r',curses.KEY_ENTER):
            if self.player.queue.items: self.player.play(getattr(self,'workspace_queue_index',0))
            return True
        return key in (curses.KEY_UP,curses.KEY_DOWN,'\n','\r',curses.KEY_ENTER)

    def workspace_mouse(self,x,y,state):
        if not self.workspace_enabled(): return False
        rects=getattr(self,'workspace_rects',{})
        target=next((name for name,(py,px,h,w) in rects.items() if py<=y<py+h and px<=x<px+w),None)
        if state & curses.BUTTON1_PRESSED and target and y==rects[target][0]:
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
                self.save_workspace(key,docking.dock(self.settings[key],source,target,side))
            return bool(source)
        return False

    def draw_workspace(self,state,top,bottom,accent):
        root=self.screen
        _,width=root.getmaxyx()
        tree=self.settings[self.workspace_key_name()]
        for panel in ('lyrics','visualizer'):
            if not self.settings[self.panel_key(panel)]: tree=docking.remove(tree,panel)
        rects=docking.rectangles(tree,top,2,max(0,bottom-top),width-4)
        self.workspace_rects=rects
        if getattr(self,'workspace_focus','songs') not in rects:
            self.workspace_focus=next(iter(rects),'songs')
        self.focus='navigation' if getattr(self,'workspace_focus','songs')=='library' else 'songs'
        active=rects.get('visualizer')
        self.visuals.configure(self.audio_config(bool(active and active[2]>=2 and active[3]>=6 and state['status']=='Playing')))
        for panel,(y,x,height,columns) in rects.items():
            if columns<3: continue
            original_hits=self.hits
            self.hits=[]
            previous_seek=self.seek_row
            self.seek_row=-1
            try:
                self.screen=root.derwin(height+3,columns,y,x)
                title=docking.PANELS[panel]
                if panel=='songs': title=self.context['title'] if self.context else self.section
                elif panel=='controls': title=f"Playback · {state['volume']}%"
                elif panel=='progress':
                    def stamp(seconds):
                        seconds=max(0,int(seconds));return f'{seconds//60}:{seconds%60:02}'
                    title=f"Progress · {stamp(state['position'])} / {stamp(state['duration'])}"
                self.button(0,0,title,lambda p=panel:self.layout_editor(selected=p),
                            accent if panel==getattr(self,'workspace_focus','songs') else curses.A_DIM)
                self.draw_workspace_panel(panel,state,height,columns,accent)
                local_seek=self.seek_row
                for hit in self.hits:
                    row,column,length,action=hit[:4]
                    if row>=height: continue
                    if len(hit)>4 and hit[4]:
                        original_hits.append((y+row,x+column,min(length,columns-column),lambda mx,a=action,offset=x:a(mx-offset),True))
                    else: original_hits.append((y+row,x+column,min(length,columns-column),action))
                if local_seek>=0: self.seek_row=y+local_seek
                else: self.seek_row=previous_seek
            finally:
                self.screen=root;self.hits=original_hits
            if panel=='songs':
                self.content_bounds=(y+1,y+height,x,x+columns)
        if not rects: self.put(top,'F7 Layout: add a panel to this workspace.',curses.A_DIM)

    def draw_workspace_panel(self,panel,state,height,width,accent):
        def line(row,text,attr=0):
            if row<height: self.put(row,text,attr,0)
        item=state['track']
        if panel=='lyrics': self.draw_lyrics(1,height,0,width-1)
        elif panel=='visualizer':
            if height>=2: visualizer.draw(self.screen,self.visuals,self.settings,(1,height-1))
        elif panel=='track':
            line(1,item['title'] if item else 'Nothing playing',accent)
            line(2,item['artist'] if item else '/ Search music')
            line(3,item.get('album','') if item else '',curses.A_DIM)
            line(4,state['status'],curses.A_DIM)
        elif panel=='progress' and height>=2:
            fraction=state['position']/max(1,state['duration'])
            self.put(1,rendering.progress_bar(fraction,max(1,width-1),self.settings['progress_style']),accent,0)
            self.seek_row=1
            self.hits.append((1,0,max(1,width-1),lambda x:self.player.seek(x/max(1,width-1)*state['duration'],absolute=True),True))
        elif panel=='controls':
            buttons=[('Space Pause' if state['status']=='Playing' else 'Space Play',self.player.pause),
                     (self.settings['key_previous']+' Previous',self.player.previous),(self.settings['key_next']+' Next',self.player.next),
                     (self.settings['key_restart']+' Restart',lambda:self.player.seek(0,absolute=True)),
                     ('- Volume',lambda:self.player.volume(self.settings['volume']-5)),
                     ('+ Volume',lambda:self.player.volume(self.settings['volume']+5))]
            row=1;column=0
            for text,action in buttons:
                if column+len(text)>=width: row+=1;column=0
                if row>=height: break
                self.button(row,column,text,action);column+=len(text)+2
        elif panel=='library':
            sections=self.QUICK_SECTIONS
            start=max(0,self.nav_index-max(0,height-3))
            for row,section in enumerate(sections[start:start+max(0,height-1)],1):
                self.button(row,0,section,lambda name=section:self.goto(name),accent if section==self.section else 0)
        elif panel=='downloads':
            self.button(0,0,'Downloads · d options',self.download_menu)
            jobs=self.player.downloads.snapshot()
            for row,job in enumerate(jobs[-(height-1):] if height>1 else [],1):
                line(row,job['title']+' · '+job['state'])
        elif panel in ('songs','queue'):
            if panel=='songs' and self.section=='Lyrics':
                self.draw_lyrics(1,height,0,width-1);return
            if panel=='songs':
                if self.section=='Queue': self.rows=self.player.queue.items
                if self.section=='History': self.rows=self.player.history
                rows=self.rows
                self.index=max(0,min(self.index,len(rows)-1))
                index=self.index
            else:
                rows=self.player.queue.items
                index=max(0,min(getattr(self,'workspace_queue_index',0),len(rows)-1))
                self.workspace_queue_index=index
            count=max(0,height-1)
            start=max(0,min(index-count//2,len(rows)-count))
            if panel=='songs': self.list_start=start
            for row,entry in enumerate(rows[start:start+count],1):
                i=start+row-1
                marker='✓ ' if panel=='songs' and i in self.marked else '▶ ' if item and entry.get('id')==item.get('id') else ''
                text=marker+entry['title']+' · '+entry['artist']
                if panel=='queue': action=lambda n=i:self.workspace_select_queue(n)
                else: action=lambda n=i:self.workspace_select_song(n)
                self.button(row,0,rendering.clip_text(text,width-1),action,self.menu_selection() if i==index else 0)
            if not rows: line(1,'/ Search music',curses.A_DIM)

    def workspace_select_song(self,index):
        self.workspace_focus='songs';self.focus='songs'
        self.index=index
        self.open_selected()

    def workspace_select_queue(self,index):
        self.workspace_focus='queue';self.focus='songs'
        self.workspace_queue_index=index
        self.player.play(index)
