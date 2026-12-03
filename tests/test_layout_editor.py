import curses
from copy import deepcopy
from unittest.mock import Mock,patch

import pytest
from tmusic import docking
from tmusic.layout_editor import Editor,share
from test_ui_layout import make_ui


def editor(size=(32,110)):
    ui=make_ui(*size,'library');ui.running=True
    ui.settings['dock_browse']=docking.split('horizontal','songs','lyrics')
    ui.apply_settings=Mock()
    return ui,Editor(ui,'dock_browse')


def test_moves_resize_and_undo_do_not_write_until_save():
    ui,edit=editor()
    before=deepcopy(ui.settings)
    with patch('curses.has_colors',return_value=False): edit.draw()
    edit.command('2');edit.command(curses.KEY_UP)
    assert edit.tree==docking.split('vertical','lyrics','songs')
    edit.command('+')
    assert share(edit.tree,'lyrics')==('vertical',55)
    edit.command('u')
    assert share(edit.tree,'lyrics')==('vertical',50)
    assert ui.settings==before
    ui.apply_settings.assert_not_called()
    assert edit.command('\n')
    ui.apply_settings.assert_called_once()
    assert ui.apply_settings.call_args.args[0]['dock_browse']==edit.tree


def test_cancel_keeps_original_settings():
    ui,edit=editor()
    edit.command('x')
    assert edit.tree=='lyrics'
    assert edit.command('\x1b')
    ui.apply_settings.assert_not_called()


def test_mouse_drop_previews_edge_before_changing_tree():
    ui,edit=editor()
    with patch('curses.has_colors',return_value=False): edit.draw()
    y,x,_,_=edit.rects['songs'];ty,tx,_,_=edit.rects['lyrics']
    before=deepcopy(edit.tree)
    edit.mouse(x+2,y+2,curses.BUTTON1_PRESSED)
    edit.mouse(tx+3,ty+1,getattr(curses,'REPORT_MOUSE_POSITION',0))
    assert edit.tree==before and edit.drop==('lyrics','above')
    with patch('curses.has_colors',return_value=False): edit.draw()
    edit.mouse(tx+3,ty+1,curses.BUTTON1_RELEASED)
    assert edit.tree==docking.split('vertical','songs','lyrics')
    ui.apply_settings.assert_not_called()


def test_click_at_outer_edge_only_selects():
    ui,edit=editor()
    with patch('curses.has_colors',return_value=False): edit.draw()
    before=deepcopy(edit.tree)
    edit.mouse(2,6,curses.BUTTON1_PRESSED)
    edit.mouse(2,6,curses.BUTTON1_RELEASED)
    assert edit.tree==before and not edit.history


@pytest.mark.parametrize('size',[(1,1),(8,25),(18,50),(24,80),(32,110),(50,180)])
def test_editor_and_drop_preview_fit_after_resize(size):
    ui,edit=editor(size)
    edit.tree=docking.preset('Standard')
    with patch('curses.has_colors',return_value=False):
        edit.draw()
        if size[0]>=18 and size[1]>=50:
            edit.drop=(None,'right');edit.draw()


def test_reset_and_undo_preserve_old_custom_layout():
    ui,edit=editor()
    before=deepcopy(edit.tree)
    edit.command('0')
    assert edit.automatic
    edit.command('u')
    assert not edit.automatic and edit.tree==before
    edit.command('0');edit.command('\n')
    assert ui.apply_settings.call_args.args[0]['dock_browse']=={}
    assert ui.apply_settings.call_args.args[0]['inline_lyrics']


def test_add_is_one_picker_and_selects_added_panel():
    ui,edit=editor()
    ui.menu=Mock(return_value=1)  # visualizer: library is first missing panel
    edit.command('a')
    ui.menu.assert_called_once()
    assert edit.selected=='visualizer'
    assert docking.leaves(edit.tree)==['songs','visualizer','lyrics']
