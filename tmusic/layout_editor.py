"""Direct layout editing with a draft, undo, and one save on completion."""
from copy import deepcopy
import curses
from . import config, docking, rendering


def share(tree,panel):
    if not tree or isinstance(tree,str): return None
    for key in ('first','second'):
        if tree[key]==panel:
            return tree['axis'],tree['ratio'] if key=='first' else 100-tree['ratio']
        found=share(tree[key],panel)
        if found: return found
    return None


class Editor:
    def __init__(self,ui,key,selected=None):
        self.ui,self.key=ui,key
        self.original=deepcopy(ui.settings[key])
        self.tree=deepcopy(self.original) or self.default_tree(ui.settings)
        for panel in ('lyrics','visualizer'):
            setting='cinema_'+panel if key=='dock_cinema' else 'inline_lyrics' if panel=='lyrics' else panel
            if not ui.settings[setting]: self.tree=docking.remove(self.tree,panel)
        self.tree=self.tree or 'track'
        self.selected=selected if selected in docking.leaves(self.tree) else docking.leaves(self.tree)[0]
        self.automatic=False
        self.history=[]
        self.rects={}
        self.buttons=[]
        self.drag=None
        self.drag_origin=None
        self.drop=None
        self.hint='Select a panel, then use arrows to move it. Or drag it to an edge.'

    def default_tree(self,settings):
        h,w=self.ui.screen.getmaxyx();cinema=self.key=='dock_cinema'
        return docking.standard(cinema,w,h-8,settings['cinema_lyrics' if cinema else 'inline_lyrics'],settings['cinema_visualizer' if cinema else 'visualizer'])

    def change(self,tree,automatic=False):
        if (tree,automatic)==(self.tree,self.automatic): return
        self.history.append((deepcopy(self.tree),self.selected,self.automatic))
        self.history=self.history[-50:]
        self.tree,self.automatic=tree,automatic
        if self.selected not in docking.leaves(tree): self.selected=docking.leaves(tree)[0]

    def move(self,side):
        if self.selected not in self.rects: return
        y,x,h,w=self.rects[self.selected];cx=x+w/2;cy=y+h/2
        candidates=[]
        for panel,(py,px,ph,pw) in self.rects.items():
            if panel==self.selected: continue
            dx,dy=px+pw/2-cx,py+ph/2-cy
            forward={'left':-dx,'right':dx,'above':-dy,'below':dy}[side]
            cross=abs(dy) if side in ('left','right') else abs(dx)
            if forward>0: candidates.append((forward+cross*2,panel))
        target=min(candidates)[1] if candidates else None
        self.change(docking.dock(self.tree,self.selected,target,side))
        self.hint='Moved '+docking.PANELS[self.selected]+' '+side+'. u undoes this move.'

    def resize(self,delta):
        current=share(self.tree,self.selected)
        if current:
            self.change(docking.resize(self.tree,self.selected,max(10,min(90,current[1]+delta))))

    def command(self,key):
        if key in ('\n','\r',curses.KEY_ENTER):
            self.ui.save_workspace(self.key,{} if self.automatic else self.tree,enable=not self.automatic)
            return True
        if key=='\x1b': return True
        panels=docking.leaves(self.tree)
        if key in ('\t',curses.KEY_BTAB):
            self.selected=panels[(panels.index(self.selected)+(-1 if key==curses.KEY_BTAB else 1))%len(panels)]
        elif isinstance(key,str) and key in '123456789':
            index=int(key)-1
            if index<len(panels): self.selected=panels[index]
        elif key in (curses.KEY_LEFT,curses.KEY_RIGHT,curses.KEY_UP,curses.KEY_DOWN):
            self.move({curses.KEY_LEFT:'left',curses.KEY_RIGHT:'right',curses.KEY_UP:'above',curses.KEY_DOWN:'below'}[key])
        elif key in ('+','='): self.resize(5)
        elif key=='-': self.resize(-5)
        elif key=='u' and self.history:
            self.tree,self.selected,self.automatic=self.history.pop()
            self.hint='Undone.'
        elif key in (curses.KEY_DC,'x'):
            if len(panels)>1: self.change(docking.remove(self.tree,self.selected))
            else: self.hint='Keep one panel. Add another before hiding this one.'
        elif key=='a':
            available=[p for p in docking.PANELS if p not in panels]
            pick=self.ui.menu('Add a panel',[docking.PANELS[p] for p in available])
            if pick is not None:
                panel=available[pick]
                self.change(docking.dock(self.tree,panel,self.selected,'right'))
                self.selected=panel
                self.hint='Added on the right. Use arrows or drag to move it.'
        elif key=='p':
            names=['Standard','Lyrics above','Cinema']
            pick=self.ui.menu('Choose a layout',names)
            if pick is not None: self.change(self.default_tree(config.DEFAULTS) if pick==0 else docking.preset(names[pick]))
        elif key=='0':
            self.change(self.default_tree(config.DEFAULTS),True)
            self.hint='Default layout selected. Enter saves; u undoes.'
        return False

    def drop_at(self,x,y):
        if self.drag is None: return None
        h,w=self.ui.screen.getmaxyx()
        if y<6: return None
        if y>=h-4: return None
        outer={'left':x<=2,'right':x>=w-4,'above':y<=6,'below':y>=h-5}
        for side,near in outer.items():
            if near: return None,side
        for panel,(py,px,ph,pw) in self.rects.items():
            if panel==self.drag or not (py<=y<py+ph and px<=x<px+pw): continue
            distances={'left':(x-px)/max(1,pw),'right':(px+pw-1-x)/max(1,pw),
                       'above':(y-py)/max(1,ph),'below':(py+ph-1-y)/max(1,ph)}
            return panel,min(distances,key=distances.get)
        return None

    def mouse(self,x,y,state):
        if state & (curses.BUTTON1_PRESSED|curses.BUTTON1_CLICKED):
            for row,column,length,key in self.buttons:
                if row==y and column<=x<column+length: return self.command(key)
            panel=next((p for p,(py,px,h,w) in self.rects.items() if py<=y<py+h and px<=x<px+w),None)
            if panel:
                self.selected=panel
                if state & curses.BUTTON1_PRESSED:
                    self.drag=panel;self.drag_origin=(x,y)
        if self.drag:
            moved=self.drag_origin and abs(x-self.drag_origin[0])+abs(y-self.drag_origin[1])>=2
            self.drop=self.drop_at(x,y) if moved else None
            if self.drop:
                target,side=self.drop
                self.hint='Drop '+side+' of '+(docking.PANELS[target] if target else 'the whole workspace')
        if state & curses.BUTTON1_RELEASED:
            if self.drop and self.drag:
                target,side=self.drop
                self.change(docking.dock(self.tree,self.drag,target,side))
            self.drag=self.drop=None
        return False

    def draw(self):
        ui=self.ui;h,w=ui.screen.getmaxyx()
        ui.screen.erase();self.buttons=[]
        if h<18 or w<50:
            ui.put(0,'Enlarge to 50 × 18 to arrange panels. Esc cancels.',x=0)
            ui.screen.refresh();return
        accent=curses.color_pair(1)|curses.A_BOLD if curses.has_colors() else curses.A_BOLD
        ui.put(0,'Arrange panels · '+('Cinema' if self.key=='dock_cinema' else 'Browse'),accent)
        rows=[[("Enter Save",'\n'),('Esc Cancel','\x1b'),('u Undo','u')],
              [('a Add','a'),('x Hide','x'),('p Presets','p'),('0 Reset','0')]]
        for row,items in enumerate(rows,1):
            x=2
            for label,key in items:
                ui.put(row,label,accent,x);self.buttons.append((row,x,len(label),key));x+=len(label)+3
        ui.put(3,'Tab / 1–9 select · Arrows move · +/- resize',curses.A_DIM)
        current=share(self.tree,self.selected)
        size=(' · '+str(current[1])+'% '+('width' if current[0]=='horizontal' else 'height')) if current else ''
        ui.put(4,docking.PANELS[self.selected]+size,accent)
        x=2
        for label,key in [('← Left',curses.KEY_LEFT),('→ Right',curses.KEY_RIGHT),('↑ Up',curses.KEY_UP),('↓ Down',curses.KEY_DOWN),('−','-'),('+','+')]:
            ui.put(5,label,accent,x);self.buttons.append((5,x,len(label),key));x+=len(label)+2
        self.rects=docking.rectangles(self.tree,6,2,h-10,w-4)
        for index,panel in enumerate(docking.leaves(self.tree),1):
            if panel not in self.rects: continue
            y,x,height,width=self.rects[panel]
            attr=accent if panel==self.selected else curses.A_DIM
            label=f'{index} '+docking.PANELS[panel]
            horizontal,vertical=('━','┃') if panel==self.selected else ('─','│')
            if width>=4 and height>=2:
                caption=rendering.clip_text(' '+label+' ',width-2)
                cells=sum(rendering.width(c) for c in caption)
                ui.put(y,'┌'+caption+horizontal*max(0,width-2-cells)+'┐',attr,x)
                ui.put(y+height-1,'└'+horizontal*(width-2)+'┘',attr,x)
                for row in range(y+1,y+height-1):
                    ui.put(row,vertical,attr,x);ui.put(row,vertical,attr,x+width-1)
            else:
                caption=rendering.clip_text('['+label+']',width-1)
                ui.put(y,caption+horizontal*max(0,width-1-sum(rendering.width(c) for c in caption)),attr,x)
        if self.drop:
            target,side=self.drop
            y,x,height,width=self.rects[target] if target else (6,2,h-10,w-4)
            if side in ('above','below'):
                ui.put(y if side=='above' else y+height-1,'━'*width,accent,x)
            else:
                for row in range(y,y+height): ui.put(row,'┃',accent,x if side=='left' else x+width-1)
        ui.put(h-3,self.hint,curses.A_DIM)
        ui.put(h-2,'Changes preview here. Enter saves · Esc cancels.',curses.A_DIM)
        ui.screen.refresh()

    def run(self):
        while self.ui.running:
            self.draw()
            key=self.ui.key()
            if key=='\x1b': return
            h,w=self.ui.screen.getmaxyx()
            if h<18 or w<50: continue
            if key==curses.KEY_MOUSE:
                try:
                    _,x,y,_,state=curses.getmouse()
                    if self.mouse(x,y,state): return
                except curses.error: pass
            elif self.command(key): return
