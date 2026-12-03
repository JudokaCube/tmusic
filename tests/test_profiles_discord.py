from copy import deepcopy
from unittest.mock import Mock,patch

import pytest
from tmusic import config,docking,layout_profiles
from tmusic.integrations import Discord
from tmusic.layout_editor import Editor
from test_ui_layout import make_ui


def test_profiles_roundtrip_and_reset_preserve_saved_profiles(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    settings=deepcopy(config.DEFAULTS)
    settings.update(dock_browse=docking.split('horizontal','lyrics','songs'),app_layout='cinema',cinema_visualizer=True)
    saved=layout_profiles.capture(settings)
    settings['layout_profiles']={'Desk':saved}
    settings.update(layout_profiles.capture(config.DEFAULTS))
    config.save(settings)
    loaded=config.load()
    assert loaded['dock_browse']=={} and loaded['layout_profiles']['Desk']==saved
    loaded.update(loaded['layout_profiles']['Desk'])
    assert loaded['app_layout']=='cinema' and loaded['cinema_visualizer']
    assert 'account' not in saved


@pytest.mark.parametrize('bad',[{'':{}},{'a'*41:{}},{'Bad':{'volume':1}},{'Bad':dict(layout_profiles.capture(config.DEFAULTS),visualizer='yes')}])
def test_reject_bad_profiles(bad):
    with pytest.raises(ValueError): config.validate({'layout_profiles':bad})


def test_profile_menu_save_load_and_reset():
    ui=make_ui(32,110,'library');ui.running=True
    ui.settings['layout_profiles']={}
    ui.apply_settings=lambda values:ui.settings.update(config.validate(ui.settings|values))
    ui.settings['dock_browse']=docking.split('horizontal','songs','queue')
    choices=iter([3,None]);ui.menu=lambda *a,**k:next(choices)
    ui.prompt=Mock(return_value='Desk')
    ui.view_menu()
    assert 'Desk' in ui.settings['layout_profiles']
    choices=iter([6]);ui.view_menu()
    assert ui.settings['dock_browse']=={} and 'Desk' in ui.settings['layout_profiles']
    choices=iter([4,0]);ui.view_menu()
    assert docking.leaves(ui.settings['dock_browse'])==['songs','queue']


def test_edit_cinema_from_browse_uses_cinema_panels():
    ui=make_ui(32,110,'library')
    edit=Editor(ui,'dock_cinema')
    assert 'track' in docking.leaves(edit.tree) and 'library' not in docking.leaves(edit.tree)


def test_hidden_panel_setting_matches_saved_arrangement():
    ui=make_ui(32,110,'library')
    ui.apply_settings=lambda values:ui.settings.update(values)
    ui.save_workspace('dock_browse','songs',enable=True)
    assert not ui.settings['inline_lyrics'] and not ui.settings['visualizer']


def state(**changes):
    return dict(track={'id':'abc','title':'Song & song','artist':'Artist','album':'Album','art':''},
                status='Playing',speed=1,position=65,duration=200,queue_length=8,index=2,view='Playlists',session_seconds=185,**changes)


def test_discord_templates_custom_buttons_and_limit():
    settings=dict(config.DEFAULTS,discord_details='{queue_length} queued / {queue_remaining} left',
                  discord_state='{session_minutes} minutes · {elapsed}/{duration} · {view}',
                  discord_button1_label='Find {artist}',discord_button1_url='https://example.com/search?q={title}',
                  discord_button2_label='Song',discord_button2_url='{track_url}')
    payload=Discord(settings).activity(state())
    assert payload['details']=='8 queued / 5 left'
    assert payload['state']=='3 minutes · 1:05/3:20 · Playlists'
    assert payload['buttons']==[{'label':'Find Artist','url':'https://example.com/search?q=Song%20%26%20song'},
                                {'label':'Song','url':'https://music.youtube.com/watch?v=abc'}]


@pytest.mark.parametrize('url',['file:///etc/passwd','javascript:alert(1)','https://user:pass@example.com','https://example.com/{unknown}','https://example.com/a b'])
def test_invalid_discord_button_url_rejected(url):
    with pytest.raises(ValueError): config.validate({'discord_button1_url':url})


@pytest.mark.parametrize('view,offline,expected',[('Search',False,'Searching: Search'),('Cinema',False,'Cinema idle'),('Home',True,'Offline: 8'),('Home',False,'Default idle')])
def test_context_idle_and_no_stale_track_links(view,offline,expected):
    settings=dict(config.DEFAULTS,offline=offline,discord_idle_details='Default idle',discord_idle_search='Searching: {view}',
                  discord_idle_cinema='Cinema idle',discord_idle_offline='Offline: {queue_length}',discord_idle_state='{title}',
                  discord_buttons_idle=True,discord_button1_label='Song',discord_button1_url='{track_url}',
                  discord_button2_label='Community',discord_button2_url='https://discord.gg/example')
    status=state();status.update(status='Stopped',view=view)
    payload=Discord(settings).activity(status)
    assert payload['details']==expected
    assert 'state' not in payload and 'timestamps' not in payload and 'assets' not in payload
    assert payload['buttons']==[{'label':'Community','url':'https://discord.gg/example'}]


def test_local_track_has_no_youtube_link_and_default_link_fits_custom_button():
    settings=dict(config.DEFAULTS,discord_button1_label='Profile',discord_button1_url='https://last.fm/user/example')
    status=state();discord=Discord(settings)
    assert len(discord.activity(status)['buttons'])==2
    status['track']['path']='/local/song.mp3'
    assert len(discord.activity(status)['buttons'])==1


def test_shortcut_labels_follow_custom_keys():
    ui=make_ui(32,110,'library')
    ui.settings.update(key_enqueue='b',key_play_pause='P',key_settings='S')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):ui.draw()
    text=' '.join(s for _,_,s in ui.screen.writes)
    assert 'b queue' in text and 'P Pause' in text and 'S Settings' in text


def test_adding_next_invalidates_prepared_audio():
    import threading
    ui=make_ui(32,110,'library');ui.player.lock=threading.RLock()
    ui.enqueue_selected(next=True)
    ui.player.invalidate.assert_called_once()


def test_queue_panel_actions_use_its_selection():
    import threading
    from tmusic.player import Queue
    ui=make_ui(32,110,'library');ui.player.lock=threading.RLock()
    ui.player.queue=Queue([dict(ui.rows[0],id=str(n)) for n in range(3)],0)
    ui.workspace_focus='queue';ui.workspace_queue_index=2;ui.index=0
    ui.action_menu=Mock(return_value='Remove from queue')
    ui.actions()
    assert [item['id'] for item in ui.player.queue.items]==['0','1']
    ui.player.stop.assert_not_called()


def test_small_panel_first_row_is_not_a_drag_handle():
    import curses
    ui=make_ui(18,50,'library')
    with patch('curses.has_colors',return_value=False),patch('tmusic.ui.visualizer.draw'):ui.draw()
    y,x,_,_=ui.workspace_rects['songs']
    if 'songs' not in ui.workspace_headings:
        assert not ui.workspace_mouse(x,y,curses.BUTTON1_PRESSED)


def test_queue_page_keeps_custom_arrangement_when_songs_are_visible():
    ui=make_ui(32,110,'library');ui.section='Queue'
    tree=docking.split('horizontal','songs','player',70)
    ui.settings['dock_browse']=tree
    assert ui.workspace_tree()==tree
