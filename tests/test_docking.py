import curses
import random
from unittest.mock import patch

import pytest
from tmusic import config, docking
from test_ui_layout import make_ui


def test_moves_preserve_every_panel_and_requested_position():
    tree=docking.preset('Standard')
    tree=docking.dock(tree,'queue','songs','below')
    tree=docking.dock(tree,'downloads','queue','right')
    for panel in docking.PANELS:
        if panel not in docking.leaves(tree): tree=docking.dock(tree,panel,None,'right')
    panels=set(docking.PANELS)
    randomizer=random.Random(42)
    for _ in range(150):
        panel,target=randomizer.sample(list(docking.PANELS),2)
        side=randomizer.choice(['left','right','above','below'])
        tree=docking.dock(tree,panel,target,side)
        docking.validate(tree)
        assert set(docking.leaves(tree))==panels
        rects=docking.rectangles(tree,0,0,200,400)
        if panel in rects and target in rects:
            y,x,h,w=rects[panel];ty,tx,th,tw=rects[target]
            assert {'left':x+w<=tx,'right':tx+tw<=x,'above':y+h<=ty,'below':ty+th<=y}[side]
        for height,width in ((1,1),(8,20),(18,50),(32,110)):
            occupied=set()
            for y,x,h,w in docking.rectangles(tree,0,0,height,width).values():
                assert 0<=x<x+w<=width and 0<=y<y+h<=height
                cells={(row,col) for row in range(y,y+h) for col in range(x,x+w)}
                assert not cells & occupied
                occupied |= cells


@pytest.mark.parametrize('bad',[[],None,False,{'axis':'bad'},'unknown',
    docking.split('horizontal','songs','songs'),docking.split('vertical','songs','lyrics',float('nan'))])
def test_rejects_bad_saved_layout(bad):
    with pytest.raises(ValueError): config.validate(dict(config.DEFAULTS,dock_browse=bad))


def test_layouts_survive_settings_roundtrip(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    values=dict(config.DEFAULTS,dock_browse=docking.preset('Lyrics above'),dock_cinema='track')
    config.save(values)
    assert config.load()==values


@pytest.mark.parametrize('size',[(18,50),(24,80),(32,110),(50,180)])
@pytest.mark.parametrize('preset',['Standard','Lyrics above','Cinema'])
@pytest.mark.parametrize('mode',['library','cinema'])
def test_workspace_draws_inside_each_panel(size,preset,mode):
    ui=make_ui(*size,mode)
    tree=docking.dock(docking.dock(docking.preset(preset),'queue',None,'left'),'downloads',None,'below')
    ui.settings.update({ui.workspace_key_name():tree,'cinema_lyrics':True,'cinema_visualizer':True})
    ui.player.queue.items=list(ui.rows)
    ui.player.downloads.snapshot.return_value=[{'title':'Download','state':'Downloading'}]
    with patch('curses.has_colors',return_value=False): ui.draw()
    for y,x,text in ui.screen.writes:
        if y>= (4 if mode=='cinema' else 6) and y<size[0]-3:
            assert any(py<=y<py+h and px<=x and x+len(text)<=px+w
                       for py,px,h,w in ui.workspace_rects.values()),(y,x,text,ui.workspace_rects)
    for hit in ui.hits:
        assert 0<=hit[0]<size[0] and 0<=hit[1]<size[1]


def test_progress_and_controls_can_share_a_row():
    ui=make_ui(32,110,'library')
    ui.settings['dock_browse']=docking.split('horizontal','progress','controls')
    with patch('curses.has_colors',return_value=False): ui.draw()
    progress=next(hit for hit in ui.hits if len(hit)>4)
    control=next(hit for hit in ui.hits if hit[0]==progress[0] and len(hit)==4)
    control[3]()
    ui.player.pause.assert_called_once()
    progress[3](progress[1]+progress[2]//2)
    assert 80<ui.player.seek.call_args.args[0]<120


def test_mouse_header_drop_docks_and_keeps_panels():
    ui=make_ui(32,110,'library')
    ui.settings['dock_browse']=docking.split('horizontal','songs','lyrics')
    ui.apply_settings=lambda values:ui.settings.update(values)
    with patch('curses.has_colors',return_value=False): ui.draw()
    sy,sx,_,_=ui.workspace_rects['songs'];ty,tx,_,_=ui.workspace_rects['lyrics']
    assert ui.workspace_mouse(sx,sy,curses.BUTTON1_PRESSED)
    assert ui.workspace_mouse(tx+4,ty,curses.BUTTON1_RELEASED)
    tree=ui.settings['dock_browse']
    assert tree==docking.split('vertical','songs','lyrics')


def test_toggle_restores_a_missing_panel():
    ui=make_ui(32,110,'library')
    ui.settings['dock_browse']='songs'
    ui.apply_settings=lambda values:ui.settings.update(values)
    ui.toggle_panel('lyrics')
    assert ui.settings['inline_lyrics']
    assert 'lyrics' in docking.leaves(ui.settings['dock_browse'])


def test_resize_and_hide_keep_remaining_layout():
    tree=docking.split('horizontal','songs',docking.split('vertical','lyrics','visualizer'))
    resized=docking.resize(tree,'visualizer',70)
    assert resized['second']['ratio']==30
    assert tree['second']['ratio']==50
    assert docking.remove(resized,'lyrics')==docking.split('horizontal','songs','visualizer')


def test_keyboard_editor_moves_panel_and_cancel_keeps_layout():
    ui=make_ui(32,110,'library');ui.running=True
    ui.settings['dock_browse']=docking.split('horizontal','songs','lyrics')
    ui.apply_settings=lambda values:ui.settings.update(values)
    keys=iter(['2',curses.KEY_UP,'\n'])
    ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False): ui.layout_editor()
    assert ui.settings['dock_browse']==docking.split('vertical','lyrics','songs')
    saved=ui.settings['dock_browse']
    keys=iter([curses.KEY_RIGHT,'\x1b'])
    with patch('curses.has_colors',return_value=False): ui.layout_editor()
    assert ui.settings['dock_browse']==saved


@pytest.mark.parametrize('section',['Lyrics','Queue','Downloads'])
def test_fullscreen_tabs_remain_accessible_without_songs_panel(section):
    ui=make_ui(32,110,'library')
    ui.settings['dock_browse']='track'
    ui.section=section
    ui.player.queue.items=[]
    with patch('curses.has_colors',return_value=False): ui.draw()
    assert ('lyrics' if section=='Lyrics' else 'songs') in ui.workspace_rects
    assert ui.workspace_key('\t')
