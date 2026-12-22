"""Named terminal shortcuts and the keyboard editor."""
import curses
from functools import lru_cache
from . import rendering

# action: default key, user-facing name
ACTIONS = {
    'play_pause': (' ', 'Play / pause'), 'next': ('n', 'Next song'),
    'previous': ('p', 'Previous song'), 'restart': ('r', 'Restart song'),
    'search': ('/', 'Search'), 'enqueue': ('a', 'Add to queue'),
    'play_next': ('N', 'Play next'), 'settings': ('s', 'Settings'),
    'queue': ('e', 'Show queue'), 'lyrics': ('l', 'Toggle lyrics'),
    'visualizer': ('v', 'Toggle visualizer'), 'actions': ('o', 'Song options'),
    'background': ('q', 'Close to background'), 'quit': ('Q', 'Quit completely'),
    'cinema': ('c', 'Toggle Cinema'), 'download': ('d', 'Download'),
    'mark': ('x', 'Select song'), 'filter': ('f', 'Search filter'),
    'discord': ('g', 'Discord settings'), 'account': ('i', 'Google account'),
    'help': ('?', 'Shortcut help'), 'layouts': ('F6', 'Layouts / profiles'),
    'arrange': ('F7', 'Arrange panels'), 'updates': ('F8', 'Updates'),
    'navigate': ('F5', 'Go to section'), 'panel': ('Tab', 'Next panel'),
    'open': ('Enter', 'Play / open'), 'back': ('Escape', 'Back'),
    'up': ('Up', 'Move selection up'), 'down': ('Down', 'Move selection down'),
    'page_up': ('PageUp', 'Page up'), 'page_down': ('PageDown', 'Page down'),
    'first': ('Home', 'First item'), 'last': ('End', 'Last item'),
    'seek_back': ('Left', 'Seek backward'), 'seek_forward': ('Right', 'Seek forward'),
    'volume_up': ('+', 'Volume up'), 'volume_down': ('-', 'Volume down'),
    'browse': ('1', 'Browse'), 'cinema_view': ('2', 'Cinema'),
    'lyrics_view': ('3', 'Lyrics view'), 'queue_view': ('4', 'Queue view'),
    'downloads_view': ('5', 'Downloads view'), 'settings_view': ('6', 'Settings view'),
    'remove': ('Delete', 'Remove selected song'), 'move_up': ('[', 'Move song up'),
    'move_down': (']', 'Move song down'), 'repeat': ('R', 'Cycle repeat mode'),
    'shuffle': ('S', 'Toggle shuffle'), 'autoplay': ('A', 'Radio after queue'),
}
ALIASES={'help_alt':'help','settings_alt':'settings','search_alt':'search','actions_alt':'actions','navigate_alt':'navigate','mark_alt':'mark','next_alt':'next','previous_alt':'previous','volume_alt':'volume_up','quit_alt':'quit'}
for action,key in zip(ALIASES,('F1','F2','F3','F4','Ctrl+K','Insert','>','<','=','F10')):
    ACTIONS[action]=(key,ACTIONS[ALIASES[action]][1]+' (alternate)')
SPECIAL = {'Tab':'\t','Enter':'\n','Escape':'\x1b','Up':curses.KEY_UP,'Down':curses.KEY_DOWN,
    'Left':curses.KEY_LEFT,'Right':curses.KEY_RIGHT,'PageUp':curses.KEY_PPAGE,
    'PageDown':curses.KEY_NPAGE,'Home':curses.KEY_HOME,'End':curses.KEY_END,
    'Delete':curses.KEY_DC,'Insert':curses.KEY_IC,'Backspace':curses.KEY_BACKSPACE,
    'Shift+Tab':curses.KEY_BTAB}
SPECIAL.update({f'F{i}':curses.KEY_F0+i for i in range(1,13)})
LAYOUTS = {'qwerty':['1234567890-=', 'qwertyuiop[]', "asdfghjkl;'", 'zxcvbnm,./'],
           'spanish':['1234567890\'¡', 'qwertyuiop`+', 'asdfghjklñ´', 'zxcvbnm,.-'],
           'azerty':['&é"\'(-è_çà)=', 'azertyuiop^$', 'qsdfghjklmù', 'wxcvbn,;:!'],
           'qwertz':['1234567890ß´', 'qwertzuiopü+', 'asdfghjklöä', 'yxcvbnm,.-']}

@lru_cache(maxsize=256)
def decode(value):
    if not value: return None
    if value == 'Space': return ' '
    if value in SPECIAL: return SPECIAL[value]
    if value.startswith('Alt+') and len(value)==5 and value[-1].isprintable(): return ('alt',value[-1])
    if value.startswith('Ctrl+') and len(value)==6 and value[-1].lower() in 'abcdefghijklmnopqrstuvwxyz':
        char=chr(ord(value[-1].lower())-96)
        if char in ('\x03','\x1a'): raise ValueError('Ctrl+C and Ctrl+Z are terminal controls')
        return curses.KEY_BACKSPACE if char=='\b' else '\n' if char=='\r' else char
    if len(value)==1 and value.isprintable(): return value
    raise ValueError('Use a character, F1–F12, a named key, Ctrl+letter, Alt+character, or blank to unbind')

def name(value): return 'Space' if value==' ' else value or 'Unbound'

def validate(settings):
    occupied={}
    for action, (_, title) in ACTIONS.items():
        value=settings['key_'+action]; code=decode(value)
        if code is None: continue
        if code in occupied: raise ValueError(f'{name(value)} is already assigned to {occupied[code]}; also used by {title}')
        occupied[code]=title

def action_for(settings, key):
    if key in ('\r',curses.KEY_ENTER): key='\n'
    if key=='\x7f': key=curses.KEY_BACKSPACE
    return next((a for a in ACTIONS if settings.get('key_'+a) and decode(settings['key_'+a])==key),None)

def capture(ui, action):
    """Record a shortcut without requiring terminal key names."""
    while ui.running:
        ui.draw(present=False)
        h,w=ui.screen.getmaxyx();box_width=min(64,max(1,w-4));x=max(0,(w-box_width)//2);y=max(0,(h-7)//2)
        ui.frame(y,x,7,box_width,'Change shortcut')
        ui.put(y+2,rendering.clip_text(ACTIONS[action][1],max(1,box_width-6)),curses.A_BOLD,x+3)
        ui.put(y+4,rendering.clip_text('Press your new key · Esc cancels',max(1,box_width-6)),curses.A_DIM,x+3)
        ui.screen.refresh()
        key=ui.key()
        if key is None or key in (curses.KEY_MOUSE,curses.KEY_RESIZE): continue
        if key=='\x1b': return
        if key in ('\r',curses.KEY_ENTER): key='\n'
        if key=='\x7f': key=curses.KEY_BACKSPACE
        if isinstance(key,tuple) and key[0]=='alt': value='Alt+'+key[1]
        elif key in SPECIAL.values(): value=next(k for k,v in SPECIAL.items() if v==key)
        elif isinstance(key,str) and len(key)==1 and 1<=ord(key)<=26: value='Ctrl+'+chr(ord(key)+64)
        else: value=key
        if isinstance(value,str):
            try: ui.apply_settings({'key_'+action:value})
            except ValueError as exc: ui.message('Shortcut taken or invalid',str(exc))
        return


def edit(ui, selected=None):
    actions=list(ACTIONS);index=actions.index(selected) if selected in actions else 0
    query='';shift='base';hovered=None
    while ui.running:
        ui.poll();ui.screen.erase();h,w=ui.screen.getmaxyx()
        page_left=max(2,(w-(99 if w>=104 else 75))//2) if w>=79 else 2
        ui.put(1,'Keyboard shortcuts',curses.A_BOLD,page_left)
        ui.put(2,'Type to find an action. Select it, press Enter, then press your new key.',curses.A_DIM,page_left)
        rows=LAYOUTS.get(ui.settings['keyboard_layout']) or ui.settings['keyboard_rows'].split('|')
        ui.put(3 if 32<=h<36 and w>=79 else 4,'F2 Layout: '+ui.settings['keyboard_layout']+'    F3 Layer: '+shift.title(),curses.A_DIM,page_left)
        filtered=[a for a in actions if query.lower() in (ACTIONS[a][1]+' '+name(ui.settings['key_'+a])).lower()]
        index=min(index,max(0,len(filtered)-1))
        occupied={decode(ui.settings['key_'+a]):a for a in actions if ui.settings['key_'+a]}
        top=4 if 32<=h<36 and w>=79 else 6;hits=[]
        if h>=32 and w>=79:
            top,hits=draw_keyboard(ui,rows,shift,occupied,top,decode(ui.settings['key_'+filtered[index]]) if filtered else None)
        else:
            ui.put(top,'Shortcuts · Enlarge the window for the keyboard map',curses.A_DIM,page_left)
            top+=2
        list_x=page_left
        index=min(index,max(0,len(filtered)-1));capacity=max(1,h-top-5);start=max(0,min(index-capacity//2,len(filtered)-capacity))
        list_width=max(1,min(99 if w>=104 else 75,w-list_x-2))
        key_width=min(16,max(8,list_width//3))
        ui.put(top,rendering.pad_text('ACTION',max(1,list_width-key_width-2))+'  '+'SHORTCUT',curses.A_DIM,list_x)
        top+=1
        for i in range(start,min(len(filtered),start+capacity)):
            a=filtered[i];shortcut=name(ui.settings['key_'+a])
            text=rendering.pad_text(ACTIONS[a][1],max(1,list_width-key_width-2))+'  '+rendering.pad_text(shortcut,key_width)
            ui.put(top+i-start,text,ui.menu_selection() if i==index else 0,list_x)
        if not filtered: ui.put(top,'No shortcuts match. Esc clears the search.',curses.A_DIM,list_x)
        if hovered and not query:
            assigned=occupied.get(decode(hovered)) if not hovered.startswith('@') else None
            ui.put(h-3,(hovered[1:].title()+' layer · click to switch') if hovered.startswith('@') else name(hovered)+' — '+(ACTIONS[assigned][1] if assigned else 'Free · click to assign'),x=page_left)
        else: ui.put(h-3,'Search: '+(query or 'type an action or key')+'  ·  '+str(len(filtered))+' actions',x=page_left)
        ui.put(h-2,'Enter record key · F6 type name · F4 reset · Esc back',curses.A_BOLD,page_left);ui.screen.refresh()
        key=ui.key()
        if key=='\x1b':
            if query: query='';index=0
            else: return
        elif key in (curses.KEY_F5,'\r','\n',curses.KEY_ENTER) and filtered:
            capture(ui,filtered[index])
        elif key==curses.KEY_MOUSE:
            try: _,mx,my,_,state=curses.getmouse()
            except curses.error: continue
            hovered=next((char for y,x,char,width in hits if y<=my<y+3 and x<=mx<x+width),None)
            if state & curses.BUTTON4_PRESSED: index=max(0,index-3)
            elif state & getattr(curses,'BUTTON5_PRESSED',0): index=min(max(0,len(filtered)-1),index+3)
            if state & (curses.BUTTON1_CLICKED|curses.BUTTON1_PRESSED):
                if top<=my<top+capacity and my-top+start<len(filtered): index=my-top+start
                char=hovered
                if char and char.startswith('@'):
                    shift='base' if shift==char[1:] else char[1:];hovered=None
                    continue
                if char is not None:
                    assigned=occupied.get(decode(char))
                    title=name(char)+(' — '+ACTIONS[assigned][1] if assigned else ' — Free')
                    choices=['Unbind']+[ACTIONS[a][1] for a in actions]
                    pick=ui.menu(title,choices,actions.index(assigned)+1 if assigned else 0)
                    if pick is not None:
                        changes={'key_'+assigned:''} if assigned else {}
                        if pick: changes['key_'+actions[pick-1]]=char
                        if changes: ui.apply_settings(changes)
        elif key==curses.KEY_F2:
            choices=list(LAYOUTS)+['custom'];pick=ui.menu('Keyboard layout',choices)
            if pick is not None:
                changes={'keyboard_layout':choices[pick]}
                if choices[pick]=='custom':
                    answer=ui.prompt('Keyboard rows, separated by |',ui.settings['keyboard_rows'])
                    if answer is None: continue
                    changes['keyboard_rows']=answer
                ui.apply_settings(changes)
        elif key==curses.KEY_F3:
            layers=['base','shift','ctrl','alt'];shift=layers[(layers.index(shift)+1)%len(layers)];hovered=None
        elif key==curses.KEY_F4:
            if ui.confirm('Restore all shortcuts?'): ui.apply_settings({'key_'+a:v[0] for a,v in ACTIONS.items()})
        elif key in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE,curses.KEY_HOME,curses.KEY_END):
            delta={curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-capacity,curses.KEY_NPAGE:capacity,curses.KEY_HOME:-len(filtered),curses.KEY_END:len(filtered)}[key]
            index=max(0,min(len(filtered)-1,index+delta))
        elif key==curses.KEY_F6 and filtered:
            a=filtered[index]
            answer=ui.prompt(ACTIONS[a][1]+' — key name (blank unbinds)',name(ui.settings['key_'+a]) if ui.settings['key_'+a] else '')
            if answer is not None:
                try: ui.apply_settings({'key_'+a:answer})
                except ValueError as exc: ui.message('Shortcut taken or invalid',str(exc))
        elif key in (curses.KEY_BACKSPACE,'\x7f','\b'): query=query[:-1];index=0
        elif isinstance(key,str) and key.isprintable(): query+=key;index=0


def key_layer(char, layer, layout):
    if layer in (True,'shift'):
        shifted=dict(zip("1234567890-=[];\'`,./\\", '!@#$%^&*()_+{}:"~<>?|'))
        if layout=='spanish': shifted=dict(zip("1234567890'¡`+´,.-º<", '!"·$%&/()=?¿^*¨;:_ª>'))
        elif layout=='qwertz': shifted=dict(zip('1234567890ß´+,.-^#<', "!\"§$%&/()=?`*;:_°'>"))
        elif layout=='azerty': shifted=dict(zip("&é\"'(-è_çà)=^$ù*,;:!²<", '1234567890°+¨£%µ?./§~>'))
        elif layout=='custom': shifted={}
        value=shifted.get(char,char.upper())
        return value if len(value)==1 else char
    if layer=='ctrl':
        if char.lower() not in 'abcdefghijklmnopqrstuvwxyz' or char.lower() in 'cz': return None
        return 'Ctrl+'+char.upper()
    if layer=='alt': return 'Alt+'+char
    return char


def draw_keyboard(ui, rows, shift, occupied, top, selected=None):
    """Center a complete keyboard; use a compact bottom row on narrow screens."""
    _,w=ui.screen.getmaxyx()
    wide=w>=104
    layout=ui.settings['keyboard_layout']
    leading={'spanish':'º','azerty':'²','qwertz':'^'}.get(layout,'`')
    trailing={'spanish':'ç','azerty':'*','qwertz':'#'}.get(layout,'\\')
    iso=layout in ('spanish','azerty','qwertz')
    body=75;total=99 if wide else body
    origin=max(2,(w-total)//2)
    hits=[]
    accent=curses.color_pair(1)|curses.A_BOLD if curses.has_colors() else curses.A_BOLD
    def cap(y,x,key,width=5,label=None):
        x+=origin
        if x+width>w-2: return
        label=label if label is not None else key or ''
        if shift in ('ctrl','alt') and key in SPECIAL and key!='Escape': key=None
        modifier=key and key.startswith('@')
        code=decode(key) if key and not modifier else None
        active=modifier and key=='@'+str(shift)
        attr=ui.menu_selection() if active or (code is not None and code==selected) else accent if code in occupied else curses.A_DIM
        ui.put(y,'╭'+'─'*(width-2)+'╮',attr,x)
        label=rendering.clip_text(label,width-2)
        padding=max(0,width-2-sum(rendering.width(c) for c in label))
        ui.put(y+1,'│'+' '*(padding//2)+label+' '*(padding-padding//2)+'│',attr,x)
        ui.put(y+2,'╰'+'─'*(width-2)+'╯',attr,x)
        if key: hits.append((y,x,key,width))
    cap(top,0,'Escape',5,'Esc')
    for i in range(1,13): cap(top,9+(i-1)*5+((i-1)//4)*3,f'F{i}')
    for i,row in enumerate(rows[:4]):
        y=top+4+i*3
        prefix=(5,7,9,12)[i]
        if i==0: cap(y,0,key_layer(leading,shift,layout),5,key_layer(leading,'shift' if shift in (True,'shift') else 'base',layout) or leading)
        elif i==1: cap(y,0,'Shift+Tab' if shift in (True,'shift') else 'Tab',prefix,'Tab')
        elif i==2: cap(y,0,None,prefix,'Caps')
        else:
            cap(y,0,'@shift',prefix-5 if iso else prefix,'Shift')
            if iso: cap(y,prefix-5,key_layer('<',shift,layout),5,'>' if shift in (True,'shift') else '<')
        # Reserve a wide final key, even for custom keyboard rows.
        limit=(12,12,11,10)[i]
        chars=row[:limit]
        for j,char in enumerate(chars):
            value=key_layer(char,shift,ui.settings['keyboard_layout'])
            label=(value if len(value or '')==1 else char).upper() if char.isalpha() else value or char
            if shift in ('ctrl','alt'): label=char.upper()
            cap(y,prefix+j*5,value,5,label)
        x=prefix+len(chars)*5;remaining=body-x
        if i==0: cap(y,x,'Backspace',remaining,'Back')
        elif i==1: cap(y,x,key_layer(trailing,shift,layout),remaining,key_layer(trailing,'shift' if shift in (True,'shift') else 'base',layout) or trailing)
        elif i==2: cap(y,x,'Enter',remaining,'Enter')
        else: cap(y,x,'@shift',remaining,'Shift')
    y=top+16
    cap(y,0,'@ctrl',8,'Ctrl');cap(y,8,'@alt',7,'Alt')
    cap(y,15,'Space' if shift in (False,True,'base','shift') else None,36,'Space')
    if wide:
        cap(y,51,'@alt',8,'Alt');cap(y,59,None,8,'Menu');cap(y,67,'@ctrl',8,'Ctrl')
        for i,key in enumerate(('Insert','Home','PageUp','Delete','End','PageDown')):
            cap(top+4+(i//3)*3,78+(i%3)*7,key,7,{'PageUp':'PgUp','PageDown':'PgDn','Insert':'Ins','Delete':'Del'}.get(key,key))
        cap(top+13,85,'Up',7,'↑')
        for i,key in enumerate(('Left','Down','Right')): cap(y,78+i*7,key,7,('←','↓','→')[i])
    else:
        for i,key in enumerate(('Left','Down','Up','Right')): cap(y,51+i*6,key,6,('←','↓','↑','→')[i])
    ui.put(top+19,'Accent: assigned   Dim: free   Highlight: selected',curses.A_DIM,origin)
    return top+21,hits
