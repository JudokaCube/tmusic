"""A searchable control desk with direct adjustments and a category rail."""
import curses
from . import config, settings_catalog as catalog
from .rendering import clip_text, width as cell_width


class SettingsDashboard:
    SHORT_NAMES={'Privacy & troubleshooting':'Privacy & diagnostics',
        'Listening history services':'Scrobbling','Activity text and privacy':'Activity & privacy',
        'Advanced Google login':'Advanced login','Advanced Discord setup':'App connection',
        'Downloads and offline mode':'Downloads & offline','Library and session':'Library & session',
        'Text and scrolling':'Text & scrolling','Colours and effects':'Colours & effects',
        'Bar visualizer and tray':'Visualizer & tray','Search and discovery':'Search & discovery',
        'External scrobblers':'Scrobbler apps'}
    QUICK = ('volume', 'quality', 'theme', 'inline_lyrics', 'visualizer',
             'offline', 'discord', '@layouts', '@signin', '@audio')

    def __init__(self, ui, page=None, query=''):
        from .ui import label, HELP
        self.ui, self.label, self.help = ui, label, HELP
        self.entries = catalog.entries()
        self.categories = ['Quick controls'] + [p.title for p in catalog.pages()] + ['Changed from defaults']
        self.category = 0
        self.section_index = 0
        self.section_focus = False
        self.scope = page.title if isinstance(page, catalog.Page) else page
        if self.scope:
            match = next((path for _, path, _ in self.entries if self.scope in path.split(' / ')), '')
            self.category = next((i for i, name in enumerate(self.categories) if match.startswith(name)), 0)
        if self.scope:
            self.section_index = next((i for i, path in enumerate(self.sections()) if self.scope in path.split(' / ')), 0)
        self.query, self.index, self.offset = query, 0, 0
        self.rail = False
        self.search_text = {}
        for key, path, description in self.entries:
            aliases = ' '.join(k+' '+self.label(k) for k, action in catalog.TOOL_KEYS.items() if key == '@'+action)
            self.search_text[key] = ' '.join((key, self.name(key), path, description, self.help.get(key, ''), aliases, catalog.SEARCH_ALIASES.get(key, ''))).lower()
        self.hits = []

    def name(self, key):
        return catalog.ACTIONS[key[1:]][0] if key.startswith('@') else self.label(key)

    def sections(self):
        if self.category in (0, len(self.categories)-1): return []
        prefix = self.categories[self.category]
        return list(dict.fromkeys(path for _, path, _ in self.entries if path == prefix or path.startswith(prefix+' / ')))

    def select_category(self, index):
        self.category = index % len(self.categories)
        self.scope = None; self.query = ''; self.index = self.offset = self.section_index = 0
        self.section_focus = False

    def select_section(self, direction):
        sections = self.sections()
        if sections:
            self.section_index = (self.section_index+direction) % len(sections)
            self.scope = None; self.query = ''; self.index = self.offset = 0

    def rows(self):
        if self.query:
            words = self.query.lower().split()
            return [entry for entry in self.entries if all(word in self.search_text[entry[0]] for word in words)]
        if self.category == 0:
            return sorted((e for e in self.entries if e[0] in self.QUICK), key=lambda e:self.QUICK.index(e[0]))
        if self.category == len(self.categories)-1:
            changed = {key for key in config.DEFAULTS if self.ui.settings[key] != config.DEFAULTS[key]}
            tools = {'@'+action for key, action in catalog.TOOL_KEYS.items() if key in changed}
            return [e for e in self.entries if e[0] in changed | tools]
        sections = self.sections()
        self.section_index = min(self.section_index, max(0, len(sections)-1))
        return [e for e in self.entries if sections and e[1] == sections[self.section_index]]

    def change(self, key, direction=0):
        ui = self.ui
        if key.startswith('@'):
            if not direction: ui.settings_action(key[1:])
            return
        value = ui.settings[key]
        choices = config.CHOICES.get(key)
        try:
            if isinstance(value, bool):
                ui.apply_settings({key: (direction > 0) if direction else not value})
            elif direction and choices:
                current = choices.index(value) if value in choices else 0
                ui.apply_settings({key: choices[(current+direction) % len(choices)]})
            elif not direction:
                ui.edit_value(key, 1)
        except Exception as exc:
            ui.message('Could not change setting', str(exc))

    def draw(self, rows):
        ui = self.ui
        h, w = ui.screen.getmaxyx()
        ui.screen.erase(); self.hits = []
        def put(y, x, text, attr=0, width=None):
            if 0 <= y < h-1 and 0 <= x < w-1:
                ui.put(y, clip_text(text, max(0, min(w-x-1, width if width is not None else w))), attr, x=x)
        put(0, 2, 'Settings', curses.A_BOLD)
        if w>=55: put(0, w-27, 'Changes save automatically', curses.A_DIM)
        put(2, 2, 'Search: '+(self.query or 'type to find any setting or tool'), curses.A_BOLD if self.query else curses.A_DIM)
        wide = w >= 110 and h >= 22
        sections = self.sections() if not self.query and len(self.sections()) > 1 else []
        section_rail = bool(sections) and w >= 75 and h >= 18
        left = (28 if wide else 2)+(28 if section_rail else 0)
        top = 7
        bottom = max(top, h-6)
        row_height = 2 if self.category == 0 and not self.query and h >= 24 else 1
        self.capacity = max(1, (bottom-top)//row_height)
        if wide:
            put(4,2,'CATEGORIES',curses.A_DIM)
            visible=max(1,bottom-6)
            start=max(0,self.category-visible+1)
            for i in range(start,min(len(self.categories),start+visible)):
                y=6+i-start
                put(y,2,('> ' if i==self.category and not self.query else '  ')+self.SHORT_NAMES.get(self.categories[i],self.categories[i]),
                    ui.menu_selection() if i==self.category and self.rail else curses.A_BOLD if i==self.category else 0,25)
                self.hits.append((y,2,27,'category',i))
        else:
            put(4,2,'< '+self.categories[self.category]+' >  [Tab: categories]',curses.A_BOLD)
            self.hits.append((4,2,w-1,'rail',0))
        for divider in ([26] if wide else [])+([54 if wide else 28] if section_rail else []):
            for row in range(4,bottom): put(row,divider,'│',curses.A_DIM)
        if section_rail:
            sx=28 if wide else 2
            put(6,sx,'SECTIONS',curses.A_DIM,26)
            capacity=max(1,bottom-8);start=max(0,self.section_index-capacity+1)
            for i in range(start,min(len(sections),start+capacity)):
                parts=sections[i].split(' / ')[1:]
                name=parts[-1] if parts else 'Overview'
                name=self.SHORT_NAMES.get(name,name)
                # Indentation makes advanced options visibly belong to their service.
                name=('  ' if len(parts)>1 else '')+name
                put(8+i-start,sx,('> ' if i==self.section_index else '  ')+name,
                    ui.menu_selection() if i==self.section_index and self.section_focus else curses.A_BOLD if i==self.section_index else 0,26)
                self.hits.append((8+i-start,sx,sx+26,'section',i))
        title='Search results' if self.query else self.categories[self.category]
        if sections:
            title=sections[self.section_index].split(' / ')[-1]
            if not section_rail:
                put(6,left,title+'  [F2 previous / F3 next]',curses.A_BOLD)
                top=8
            else: put(6,left,title,curses.A_BOLD);top=8
        elif wide: put(4,left,title,curses.A_BOLD)
        self.capacity=max(1,(bottom-top)//row_height)
        self.index = min(self.index, max(0, len(rows)-1))
        self.offset = max(0, min(self.offset, self.index))
        if self.index >= self.offset+self.capacity: self.offset = self.index-self.capacity+1
        width = max(1, w-left-2)
        for i in range(self.offset, min(len(rows), self.offset+self.capacity)):
            key = rows[i][0]; selected = i == self.index and not self.rail and not self.section_focus
            value = '[Open]' if key.startswith('@') else ('[ ON ]' if ui.settings[key] else '[ off ]') if isinstance(ui.settings[key], bool) else ui.setting_value(key)
            if key == '@external_scrobbler': value = '['+ui.setting_value('external_scrobbler')+']'
            if key in ('lastfm','listenbrainz') and ui.settings[key] and ui.settings['external_scrobbler'] != 'none': value = '[Paused]'
            if key == 'volume' and width >= 55:
                level = max(0, min(10, round(ui.settings[key]/10)))
                value = '['+'='*level+'-'*(10-level)+'] '+value
            if key in config.CHOICES: value = '< '+value+' >'
            value = clip_text(value, max(6, width//2))
            name = clip_text(self.name(key), max(1, width-sum(cell_width(c) for c in value)-4))
            line = ('> ' if selected else '  ')+name
            line += ' '*max(1, width-sum(cell_width(c) for c in line+value))+value
            y = top+(i-self.offset)*row_height
            put(y, left, line, ui.menu_selection() if selected else 0, width)
            self.hits.append((y, left, w-1, 'row', i))
            if row_height==2:
                summary=rows[i][2] if key.startswith('@') else ui.setting_help(key)
                put(y+1,left+2,summary,curses.A_DIM,width-2)
                self.hits.append((y+1,left,w-1,'row',i))
        if not rows: put(top, left, 'No matches. Try another word or press Esc.')
        if rows and h >= 12:
            key, path, description = rows[self.index]
            put(h-5, 2, path+'  |  '+str(self.index+1)+'/'+str(len(rows)), curses.A_DIM)
            put(h-4, 2, description if key.startswith('@') else ui.setting_help(key))
        hint = ('Categories: Up/Down choose  |  Enter controls  |  Tab '+('sections' if sections else 'controls')) if self.rail else 'Sections: Up/Down choose  |  Enter controls  |  Tab controls' if self.section_focus else 'Tab focus  |  Arrows move/adjust  |  F2/F3 sections' if sections else 'Tab categories/controls  |  Up/Down move  |  Left/Right adjust'
        put(h-3, 2, hint)
        put(h-2, 2, 'Enter open/toggle  |  Type search  |  Esc clear/back', curses.A_BOLD)
        self.hits = [(y,max(0,left),min(w-1,right),kind,i) for y,left,right,kind,i in self.hits
                     if 0 <= y < h-1 and max(0,left) < min(w-1,right)]
        ui.screen.refresh()

    def run(self):
        ui = self.ui
        while ui.running:
            ui.poll()
            rows = self.rows()
            self.draw(rows)
            key = ui.key()
            if key is None: continue
            if key == '\x1b':
                if self.query: self.query = ''; self.index = self.offset = 0
                else: return
            elif key in ('\t', curses.KEY_BTAB):
                zones = ['controls', 'categories'] + (['sections'] if len(self.sections()) > 1 and not self.query else [])
                current = 'categories' if self.rail else 'sections' if self.section_focus else 'controls'
                zone = zones[(zones.index(current) + (-1 if key == curses.KEY_BTAB else 1)) % len(zones)]
                self.rail = zone == 'categories'; self.section_focus = zone == 'sections'
            elif key in (curses.KEY_F2, curses.KEY_F3):
                self.select_section(-1 if key == curses.KEY_F2 else 1)
            elif key == curses.KEY_MOUSE:
                try: _, x, y, _, state = curses.getmouse()
                except curses.error: continue
                if state & (curses.BUTTON4_PRESSED | getattr(curses,'BUTTON5_PRESSED',0)):
                    delta=-3 if state & curses.BUTTON4_PRESSED else 3
                    target=next((kind for hy,lo,hi,kind,i in self.hits if y==hy and lo<=x<hi),None)
                    if target=='category': self.select_category(self.category+delta)
                    elif target=='section': self.select_section(delta)
                    else: self.index=max(0,min(len(rows)-1,self.index+delta))
                elif state & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED):
                    for hy, lo, hi, kind, i in self.hits:
                        if y == hy and lo <= x < hi:
                            if kind == 'category':
                                self.select_category(i); self.rail = False
                            elif kind == 'rail': self.rail = True; self.section_focus = False
                            elif kind in ('section_prev','section_next'): self.select_section(-1 if kind == 'section_prev' else 1)
                            elif kind == 'section':
                                self.select_section(i-self.section_index); self.rail = self.section_focus = False
                            else:
                                self.index = i; self.rail = self.section_focus = False
                                self.change(rows[i][0])
                            break
            elif key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_LEFT, curses.KEY_RIGHT):
                direction = -1 if key in (curses.KEY_UP, curses.KEY_LEFT) else 1
                if self.rail:
                    self.select_category(self.category+direction)
                elif self.section_focus: self.select_section(direction)
                elif key in (curses.KEY_UP, curses.KEY_DOWN):
                    self.index = max(0, min(len(rows)-1, self.index+direction))
                elif rows: self.change(rows[self.index][0], direction)
            elif key in (curses.KEY_HOME, curses.KEY_END):
                self.index = 0 if key == curses.KEY_HOME else max(0,len(rows)-1)
            elif key in (curses.KEY_NPAGE, curses.KEY_PPAGE):
                self.index = max(0, min(len(rows)-1, self.index + self.capacity*(1 if key == curses.KEY_NPAGE else -1)))
            elif key in ('\n', '\r', curses.KEY_ENTER):
                if self.rail or self.section_focus: self.rail = self.section_focus = False
                elif rows: self.change(rows[self.index][0])
            elif key in (curses.KEY_BACKSPACE, '\x7f', '\b', '\x15'):
                self.query = '' if key == '\x15' else self.query[:-1]
                self.index = self.offset = 0
            elif isinstance(key, str) and key.isprintable():
                self.query += key; self.rail = self.section_focus = False; self.index = self.offset = 0
