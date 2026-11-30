from unittest.mock import patch
from PIL import Image
import pytest
from tmusic.artwork import Painter
from test_ui_layout import Screen,make_ui


@pytest.mark.parametrize('colors,pairs',[(0,0),(8,64),(8,256),(256,256),(256,65536)])
def test_artwork_renders_with_limited_terminal_colors(colors,pairs):
    screen=Screen(24,80)
    image=Image.new('RGB',(80,80),(240,130,30))
    with patch('curses.has_colors',return_value=colors>0),patch('curses.COLORS',colors,create=True),patch('curses.COLOR_PAIRS',pairs,create=True),patch('curses.init_pair') as init,patch('curses.color_pair',side_effect=lambda n:n):
        Painter().draw(screen,image,5,50,20,10)
    assert screen.writes
    assert any(text.strip() for _,_,text in screen.writes)
    assert all(call.args[0]<pairs for call in init.call_args_list)


@pytest.mark.parametrize('visualizer',[False,True])
def test_artwork_visible_in_standard_terminal(visualizer):
    ui=make_ui(24,80,'library')
    ui.settings['visualizer']=visualizer
    ui.art=Image.new('RGB',(80,80),'white');ui.painter=Painter()
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):ui.draw()
    assert any('@' in text for _,_,text in ui.screen.writes)
    assert any('View' in text for _,_,text in ui.screen.writes)


def test_cinema_accessible_from_view_menu():
    ui=make_ui(24,80,'library');ui.running=True
    ui.menu=lambda *args,**kwargs:2
    changes=[];ui.apply_settings=lambda value:changes.append(value)
    ui.view_menu()
    assert changes==[{'app_layout':'cinema'}]
