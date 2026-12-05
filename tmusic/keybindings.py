"""Named terminal shortcuts and the keyboard editor."""
import curses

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

def edit(ui, selected=None):
    actions=list(ACTIONS);index=actions.index(selected) if selected in actions else 0
    query='';shift=False;hovered=None
    while ui.running:
        ui.poll();ui.screen.erase();h,w=ui.screen.getmaxyx()
        ui.put(0,'KEYBOARD  /  Enter changes a shortcut',curses.A_BOLD)
        rows=LAYOUTS.get(ui.settings['keyboard_layout']) or ui.settings['keyboard_rows'].split('|')
        ui.put(2,'Layout: '+ui.settings['keyboard_layout']+'   F2 layout / F3 Shift layer',curses.A_DIM)
        occupied={decode(ui.settings['key_'+a]):a for a in actions if ui.settings['key_'+a]}
        top=4;hits=[]
        if h>=30 and w>=86:
            top,hits=draw_keyboard(ui,rows,shift,occupied,top)
        else:
            ui.put(top,'Shortcuts · Enlarge the window for the keyboard map',curses.A_DIM)
            top+=2
        filtered=[a for a in actions if query.lower() in (ACTIONS[a][1]+' '+name(ui.settings['key_'+a])).lower()]
        index=min(index,max(0,len(filtered)-1));capacity=max(1,h-top-4);start=max(0,index-capacity+1)
        for i in range(start,min(len(filtered),start+capacity)):
            a=filtered[i];ui.put(top+i-start,f'{name(ui.settings["key_"+a]):12} {ACTIONS[a][1]}',ui.menu_selection() if i==index else 0)
        if hovered and not query:
            assigned=occupied.get(decode(hovered))
            ui.put(h-3,name(hovered)+' — '+(ACTIONS[assigned][1] if assigned else 'Free · click to assign'))
        else: ui.put(h-3,'Search: '+query)
        ui.put(h-2,'Enter edit / F5 press key / F4 reset / Esc back',curses.A_BOLD);ui.screen.refresh()
        key=ui.key()
        if key=='\x1b':
            if query: query='';index=0
            else: return
        elif key==curses.KEY_F5 and filtered:
            ui.put(h-3,'Press the new shortcut (Esc cancels)');ui.screen.refresh()
            captured=None
            while captured is None and ui.running: captured=ui.key()
            if captured=='\x1b': continue
            if isinstance(captured,tuple) and captured[0]=='alt': value='Alt+'+captured[1]
            elif captured in SPECIAL.values(): value=next(k for k,v in SPECIAL.items() if v==captured)
            elif isinstance(captured,str) and len(captured)==1 and 1<=ord(captured)<=26: value='Ctrl+'+chr(ord(captured)+64)
            else: value=captured
            if isinstance(value,str):
                try: ui.apply_settings({'key_'+filtered[index]:value})
                except ValueError as exc: ui.message('Shortcut taken or invalid',str(exc))
        elif key==curses.KEY_MOUSE:
            try: _,mx,my,_,state=curses.getmouse()
            except curses.error: continue
            hovered=next((char for y,x,char,width in hits if y<=my<y+3 and x<=mx<x+width),None)
            if state & (curses.BUTTON1_CLICKED|curses.BUTTON1_PRESSED):
                char=hovered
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
        elif key==curses.KEY_F3: shift=not shift
        elif key==curses.KEY_F4:
            if ui.confirm('Restore all shortcuts?'): ui.apply_settings({'key_'+a:v[0] for a,v in ACTIONS.items()})
        elif key in (curses.KEY_UP,curses.KEY_DOWN): index=max(0,min(len(filtered)-1,index+(-1 if key==curses.KEY_UP else 1)))
        elif key in ('\r','\n',curses.KEY_ENTER) and filtered:
            a=filtered[index]
            answer=ui.prompt(ACTIONS[a][1]+' — key name (blank unbinds)',name(ui.settings['key_'+a]) if ui.settings['key_'+a] else '')
            if answer is not None:
                try: ui.apply_settings({'key_'+a:answer})
                except ValueError as exc: ui.message('Shortcut taken or invalid',str(exc))
        elif key in (curses.KEY_BACKSPACE,'\x7f','\b'): query=query[:-1];index=0
        elif isinstance(key,str) and key.isprintable(): query+=key;index=0


def draw_keyboard(ui, rows, shift, occupied, top):
    """Draw staggered keycaps; keep the action list usable below the map."""
    h,w=ui.screen.getmaxyx()
    hits=[]
    accent=curses.color_pair(1)|curses.A_BOLD if curses.has_colors() else curses.A_BOLD
    def cap(y,x,key,width=5,label=None):
        if x+width>=w-1: return
        attr=accent if decode(key) in occupied else curses.A_DIM
        label=label or key
        ui.put(y,'╭'+'─'*(width-2)+'╮',attr,x)
        ui.put(y+1,'│'+label[:width-2].center(width-2)+'│',attr,x)
        ui.put(y+2,'╰'+'─'*(width-2)+'╯',attr,x)
        hits.append((y,x,key,width))
    cap(top,2,'Escape',7,'Esc')
    for i in range(1,13): cap(top,10+(i-1)*5,f'F{i}')
    shifted=dict(zip("1234567890-=[];\'`,./", '!@#$%^&*()_+{}:"~<>?'))
    for i,row in enumerate(rows[:4]):
        y=top+3+i*3;x=2+(0,8,5,8)[i]
        if i==1: cap(y,2,'Tab',8)
        for char in row:
            value=(shifted.get(char,char.upper()) if ui.settings['keyboard_layout']=='qwerty' else char.upper()) if shift else char
            if len(value)!=1: value=char
            cap(y,x,value);x+=5
        if i==0: cap(y,x,'Backspace',9,'Back')
        if i==2: cap(y,x,'Enter',9)
    y=top+15
    cap(y,10,'Space',35)
    for i,key in enumerate(('Left','Down','Up','Right')): cap(y,47+i*7,key,7)
    if w>=105:
        for i,key in enumerate(('Insert','Home','PageUp','Delete','End','PageDown')):
            cap(top+3+(i//3)*3,80+(i%3)*8,key,8)
    ui.put(top+18,'Accent: assigned   Dim: free   Click a key to choose its action',curses.A_DIM)
    return top+20,hits
