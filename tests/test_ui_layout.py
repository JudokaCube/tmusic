"""Check layout bounds without depending on a particular terminal emulator."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from tmusic import config, lyrics, rendering
from tmusic.service import track
from tmusic.ui import UI


class Screen:
    def __init__(self,h,w,origin=(0,0),writes=None):
        self.h,self.w,self.origin=h,w,origin
        self.writes=[] if writes is None else writes
    def getmaxyx(self): return self.h,self.w
    def erase(self): pass
    def refresh(self): pass
    def addstr(self,y,x,text,attr=0):
        assert 0<=y<self.h and 0<=x<self.w
        assert x+sum(rendering.width(c) for c in text)<=self.w
        self.writes.append((self.origin[0]+y,self.origin[1]+x,text))
    def derwin(self,h,w,y,x):
        assert 0<=y and 0<=x and y+h<=self.h and x+w<=self.w
        return Screen(h,w,(self.origin[0]+y,self.origin[1]+x),self.writes)


def make_ui(h,w,mode):
    ui=UI.__new__(UI)
    ui.screen=Screen(h,w)
    ui.settings=dict(config.DEFAULTS,app_layout=mode,visualizer=True,border='none')
    item=track({'videoId':'abc','title':'普通话 café','artists':[{'name':'Artist'}],'duration':'3:20'})
    ui.player=Mock()
    ui.player.status.return_value=dict(track=item,duration=200,position=10,status='Playing',volume=70)
    ui.player.document=lyrics.parse_lrc('[00:00]A lyric line')
    ui.player.position=10;ui.player.loading=False;ui.player.message=''
    ui.service=Mock();ui.service.connected.return_value=True
    ui.rows=[item]*40;ui.index=0;ui.context=None;ui.section='Search';ui.focus='songs'
    ui.nav_index=0;ui.visuals=Mock();ui.marked=set();ui.notice=''
    return ui


@pytest.mark.parametrize('mode',['library','cinema'])
@pytest.mark.parametrize('size',[(1,1),(8,25),(18,50),(24,80),(24,100),(32,110),(50,180)])
def test_layout_stays_in_terminal_and_visualizer_has_own_region(mode,size):
    ui=make_ui(*size,mode)
    def draw_viz(screen,engine,settings,panel):
        y,height=panel
        global_y=screen.origin[0]+y
        py,px,ph,pw=ui.workspace_rects['visualizer']
        assert py<=global_y<global_y+height<=py+ph
        assert px<=screen.origin[1]<px+pw
        # Lyrics and sidebar labels must not fall into the spectrum.
        assert not any(global_y<=row<global_y+height and col>=screen.origin[1] and text.strip(' │║')
                       for row,col,text in ui.screen.writes)
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw',side_effect=draw_viz):
        ui.draw()
        ui.section='Lyrics'
        ui.screen.writes.clear()
        ui.draw()


def test_frame_keeps_right_border_and_clips_long_title():
    ui=make_ui(24,80,'library')
    with patch('curses.has_colors',return_value=False):
        ui.frame(2,2,12,76,'A title '*100)
    top=ui.screen.writes[0]
    assert top[2].endswith('╮')
    assert len(top[2])==76
    assert len(ui.screen.writes[-1][2])<=72


def test_settings_search_matches_description_and_keeps_query():
    ui=make_ui(24,80,'library');ui.running=True
    ui.draw=Mock()
    keys=iter(list('microphone')+['\n'])
    ui.key=lambda:next(keys)
    query=['']
    with patch('curses.has_colors',return_value=False):
        assert ui.menu('Settings',['Volume','Audio capture'],search_terms=['','Desktop output, no microphone'],query_state=query)==1
    assert query==['microphone']


def test_long_menu_search_does_not_cross_border():
    ui=make_ui(24,50,'library');ui.running=True
    ui.draw=Mock();ui.key=lambda:'\x1b'
    with patch('curses.has_colors',return_value=False):
        ui.menu('Settings',['Volume'],query_state=['a'*1000])
    query_line=next(text for _,_,text in ui.screen.writes if text.startswith('⌕'))
    assert sum(rendering.width(c) for c in query_line)<=42


@pytest.mark.parametrize('border',['rounded','line','double','none'])
@pytest.mark.parametrize('width',['compact','balanced','wide'])
def test_menu_styles_fit_small_and_large_windows(border,width):
    for height,columns in [(12,40),(24,80),(40,160)]:
        ui=make_ui(height,columns,'library');ui.running=True
        ui.settings.update(menu_border=border,menu_width=width)
        ui.draw=Mock();ui.key=lambda:'\x1b'
        with patch('curses.has_colors',return_value=False):
            ui.menu('Appearance',['Theme','Selection style','Border']*10)
        assert any('1 / 30' in text for _,_,text in ui.screen.writes)


def test_menu_styles_validate_and_keep_existing_preferences():
    values=config.validate({'menu_border':'double','menu_highlight':'bold','menu_marker':'dot','menu_width':'wide','menu_counts':False})
    assert values['menu_border']=='double'
    assert values['menu_highlight']=='bold'
    with pytest.raises(ValueError):config.validate({'menu_border':'unknown'})


def test_legacy_artwork_preference_is_removed():
    settings=config.validate({'album_art':True,'app_layout':'split'})
    assert 'album_art' not in settings
    assert settings['app_layout']=='library' and settings['inline_lyrics']
    assert all('album_art' not in keys for keys in config.CATEGORIES.values())


def test_grouped_actions_return_to_parent_and_keep_tools_accessible():
    ui=make_ui(24,80,'library');ui.running=True
    answers=iter([1,None,1,1])
    shown=[]
    def menu(title,values):
        shown.append((title,values))
        return next(answers)
    ui.menu=menu
    result=ui.action_menu(['Play','Rename','Delete'],{'Playlists':['Rename','Delete']},None)
    assert result=='Delete'
    assert shown[0][1]==['Play','Playlists…']
    assert shown[1][1]==['Rename','Delete']
    assert shown[2][1]==shown[0][1]


def test_cinema_view_describes_song_instead_of_artwork():
    ui=make_ui(32,110,'cinema')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):
        ui.draw()
    assert any('CINEMA' in text for _,_,text in ui.screen.writes)
    assert any('普通话 café' in text for _,_,text in ui.screen.writes)
    assert any('1 Browse' in text for _,_,text in ui.screen.writes)


def test_help_text_scrolls_on_small_terminals():
    import curses
    ui=make_ui(12,40,'library');ui.running=True;ui.draw=Mock()
    keys=iter([curses.KEY_NPAGE]*12+['\x1b'])
    ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):
        ui.message('Guide',' '.join(['example']*100)+ ' LASTWORD')
    assert any('LASTWORD' in text for _,_,text in ui.screen.writes)


def test_plain_lyrics_can_still_be_scrolled():
    ui=make_ui(24,80,'library');ui.section='Lyrics';ui.index=5
    ui.player.document=SimpleNamespace(lines=[],plain='\n'.join(f'Line {i}' for i in range(20)))
    ui.draw_lyrics(7,12,2,77)
    assert ui.screen.writes[0][2]=='Line 5'
    assert ui.screen.writes[-1][2]=='Line 9'


def test_numbered_tabs_restore_browse_results():
    ui=make_ui(32,110,'library')
    original=list(ui.rows)
    ui.job=None
    def goto(section):
        ui.section=section;ui.rows=[];ui.index=0
    ui.goto=goto
    ui.activate_tab(4)
    assert ui.section=='Queue'
    ui.activate_tab(1)
    assert ui.section=='Search' and ui.rows==original
    ui.settings_menu=Mock()
    ui.activate_tab(6)
    ui.settings_menu.assert_called_once()


def test_cinema_keeps_lyrics_and_library_out_of_view():
    ui=make_ui(32,110,'cinema')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):
        ui.draw()
    text=' '.join(value for _,_,value in ui.screen.writes)
    assert 'CINEMA' in text and '1 Browse' in text
    assert 'A lyric line' not in text and 'LIBRARY' not in text


@pytest.mark.parametrize('size',[(18,50),(24,80),(32,110),(50,180)])
@pytest.mark.parametrize('mode',['library','cinema'])
@pytest.mark.parametrize('show_lyrics',[False,True])
@pytest.mark.parametrize('show_visualizer',[False,True])
def test_inline_panels_fit_without_overlapping(size,mode,show_lyrics,show_visualizer):
    ui=make_ui(*size,mode)
    ui.settings.update(inline_lyrics=show_lyrics,cinema_lyrics=show_lyrics,
                       visualizer=show_visualizer,cinema_visualizer=show_visualizer)
    def draw_viz(screen,engine,settings,panel):
        y,height=panel
        y+=screen.origin[0]
        assert not any(y<=row<y+height and col>=screen.origin[1] and value.strip(' │║')
                       for row,col,value in ui.screen.writes)
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw',side_effect=draw_viz):
        ui.draw()
    text=' '.join(value for _,_,value in ui.screen.writes)
    assert 'Lyrics: '+('On' if show_lyrics else 'Off') in text
    assert 'Visualizer: '+('On' if show_visualizer else 'Off') in text
    if not show_lyrics: assert 'A lyric line' not in text
    else: assert 'A lyric line' in text


def test_panel_choices_are_independent_between_views():
    ui=make_ui(32,110,'library')
    ui.apply_settings=lambda values:ui.settings.update(values)
    ui.toggle_panel('lyrics')
    assert not ui.settings['inline_lyrics']
    ui.settings['app_layout']='cinema'
    ui.toggle_panel('lyrics');ui.toggle_panel('visualizer')
    assert ui.settings['cinema_lyrics'] and ui.settings['cinema_visualizer']
    assert not ui.settings['inline_lyrics']


def test_library_at_standard_width_and_direct_cinema_action():
    ui=make_ui(28,80,'library')
    ui.settings.update(inline_lyrics=False,visualizer=False)
    ui.activate_tab=Mock()
    with patch('curses.has_colors',return_value=False): ui.draw()
    text=' '.join(value for _,_,value in ui.screen.writes)
    assert 'LIBRARY' in text and '2 Cinema' in text and '6 Settings' in text
    assert 'PLAYER' in text
    row,x,label=next(write for write in ui.screen.writes if write[2].startswith('2 Cinema'))
    next(hit for hit in ui.hits if hit[:2]==(row,x))[3]()
    ui.activate_tab.assert_called_once_with(2)


def test_tab_only_focuses_interactive_visible_panels():
    ui=make_ui(28,80,'library')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'): ui.draw()
    ui.workspace_focus='songs'
    assert ui.workspace_key('\t')
    assert ui.workspace_focus=='library'
    assert ui.workspace_key('\t')
    assert ui.workspace_focus=='songs'


def test_mouse_wheel_scrolls_library_without_moving_song_selection():
    ui=make_ui(28,80,'library')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'): ui.draw()
    ui.scroll_at(5,8,3)
    assert ui.nav_index==3 and ui.index==0
    assert ui.focus=='navigation'
    ui.scroll_at(30,ui.content_bounds[0],3)
    assert ui.index==3


def test_song_table_aligns_unicode_and_mouse_rows():
    ui=make_ui(32,150,'library')
    ui.settings.update(inline_lyrics=False,visualizer=False)
    with patch('curses.has_colors',return_value=False): ui.draw()
    top,bottom,left,right=ui.content_bounds
    assert any(row==top-1 and 'Title' in text and 'Artist' in text for row,col,text in ui.screen.writes)
    song_hits=[hit for hit in ui.hits if hit[0]==top and hit[1]==left]
    assert len(song_hits)==1
    ui.open_selected=Mock()
    song_hits[0][3]()
    assert ui.index==ui.list_start
    assert all(length>0 for _,_,length,*_ in ui.hits)


def test_unknown_track_ids_do_not_mark_every_row_playing():
    ui=make_ui(24,80,'library')
    ui.rows=[dict(title='Local song',artist='Artist',id='',path='/other.wav',duration=0)]
    state=dict(track=dict(id='',path='/playing.wav'),status='Playing')
    ui.hits=[]
    with patch('curses.has_colors',return_value=False):
        ui.draw_workspace_panel('songs',state,10,60,1)
    assert not any(text.startswith('>') for _,_,text in ui.screen.writes)


def test_buttons_ignore_offscreen_and_empty_hit_areas():
    ui=make_ui(24,80,'library');ui.hits=[]
    with patch('curses.has_colors',return_value=False):
        ui.button(1,90,'Hidden',Mock())
        ui.button(-1,1,'Hidden',Mock())
        ui.button(1,2,'Hidden',Mock(),width=0)
    assert ui.hits==[]


def test_toolbar_keeps_help_and_never_partially_draws_actions():
    ui=make_ui(24,50,'library')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):ui.draw()
    row=[text for y,x,text in ui.screen.writes if y==1]
    assert '? Help' in row and 'F5 Menu' in row
    assert all(text in ('tmusic','? Help','1 Browse','2 Cinema','F5 Menu','s Settings','F6 Layouts','i Account') for text in row)


def test_player_retains_volume_controls_in_small_window():
    ui=make_ui(18,50,'library');ui.settings.update(inline_lyrics=False,visualizer=False)
    with patch('curses.has_colors',return_value=False):ui.draw()
    y,x,h,w=ui.workspace_rects['player']
    controls=[text for row,col,text in ui.screen.writes if y<row<y+h-1]
    assert 'Space Pause' in controls and '- Vol' in controls and '+ 70%' in controls


def test_default_sidebar_does_not_expand_with_large_terminal():
    from tmusic import docking
    for w in (80,110,180):
        rects=docking.rectangles(docking.standard(width=w,height=30),0,0,30,w)
        assert 21<=rects['library'][3]<=25


def test_panel_heading_click_focuses_without_opening_editor():
    ui=make_ui(28,110,'library');ui.layout_editor=Mock()
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):ui.draw()
    y,x,h,w=ui.workspace_rects['library']
    next(hit for hit in ui.hits if hit[:2]==(y,x))[3]()
    assert ui.focus=='navigation' and ui.workspace_focus=='library'
    ui.layout_editor.assert_not_called()


def test_help_uses_configured_shortcuts():
    ui=make_ui(28,110,'library');ui.running=True
    ui.settings.update(key_search='Ctrl+F',key_open='F9')
    ui.menu=Mock(side_effect=[0,None]);ui.message=Mock()
    ui.help()
    message=ui.message.call_args.args[1]
    assert 'Ctrl+F' in message and 'F9' in message and 'Press /' not in message


def test_shift_tab_cycles_panels_backwards():
    import curses
    ui=make_ui(28,110,'library')
    ui.workspace_rects={'library':(0,0,10,20),'songs':(0,21,10,40),'queue':(0,62,10,30)}
    ui.workspace_focus='songs'
    assert ui.workspace_key(curses.KEY_BTAB)
    assert ui.workspace_focus=='library'
    assert ui.workspace_key(curses.KEY_BTAB)
    assert ui.workspace_focus=='queue'
