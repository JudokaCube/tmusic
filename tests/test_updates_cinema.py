import json
import time
from unittest.mock import Mock, patch

import pytest
from tmusic import config, updates
from tmusic.integrations import Discord
from test_ui_layout import make_ui


def test_update_check_pins_commit_and_caches(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'CACHE',tmp_path)
    commit=Mock();commit.json.return_value={'sha':'a'*40}
    version=Mock(text='__version__ = "9.0.0"')
    with patch.object(updates.requests,'get',side_effect=[commit,version]) as get:
        result=updates.check()
        assert result['version']=='9.0.0' and updates.available(result)
        assert '/'+('a'*40)+'/' in get.call_args.args[0]
        assert updates.check()==result
        assert get.call_count==2


def test_corrupt_update_cache_recovers(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'CACHE',tmp_path)
    config.write_json(tmp_path/'update.json',{'version':'bad','checked':'wrong'})
    commit=Mock();commit.json.return_value={'sha':'a'*40}
    with patch.object(updates.requests,'get',side_effect=[commit,Mock(text='__version__ = "9.0.0"')]):
        assert updates.check()['version']=='9.0.0'


def test_update_install_uses_running_venv_and_fixed_official_url():
    with patch.object(updates.sys,'prefix','/tmp/venv'),patch.object(updates.sys,'base_prefix','/usr'), \
         patch.object(updates.subprocess,'run',return_value=Mock(returncode=0)) as run:
        assert 'Restart' in updates.install({'sha':'b'*40,'version':'9.0.0'})
        command=run.call_args.args[0]
        assert command[0]==updates.sys.executable
        assert command[-1]=='https://github.com/JudokaCube/tmusic/archive/'+('b'*40)+'.zip'
        assert run.call_args.kwargs['timeout']==300
        with pytest.raises(ValueError): updates.install({'sha':'../bad','version':'9.0.0'})
        with pytest.raises(ValueError): updates.install({'sha':'b'*40,'version':'0.0.1'})


def test_update_rejects_system_python():
    with patch.object(updates.sys,'prefix','/usr'),patch.object(updates.sys,'base_prefix','/usr'):
        with pytest.raises(ValueError,match='virtual environment'): updates.install({'sha':'a'*40,'version':'9.0.0'})


@pytest.mark.parametrize('action',[0,1,2])
def test_cinema_search_can_play_or_queue_without_leaving(action):
    ui=make_ui(32,110,'cinema');ui.running=True
    item=ui.rows[0]
    answers=iter([0,action,None])
    ui.menu=lambda *a,**k:next(answers)
    ui.enqueue_selected=Mock()
    ui.search_results([item])
    assert ui.settings['app_layout']=='cinema'
    if action==0: ui.player.play_items.assert_called_once_with([item])
    elif action==1: ui.enqueue_selected.assert_called_once_with(item=item)
    else: ui.enqueue_selected.assert_called_once_with(next=True,item=item)


def test_cinema_collection_opens_its_tracks():
    ui=make_ui(32,110,'cinema');ui.running=True
    album={'id':None,'title':'Album','artist':'Artist'}
    answers=iter([0]);ui.menu=lambda *a,**k:next(answers)
    ui.background=Mock()
    ui.search_results([album])
    callback=ui.background.call_args.args[1]
    ui.search_results=Mock()
    callback(['song'])
    ui.search_results.assert_called_once_with(['song'],album)


def test_idle_discord_custom_text_and_no_stale_track_data():
    ui=make_ui(32,110,'library');item=ui.rows[0]
    discord=Discord(dict(config.DEFAULTS,discord=True,discord_idle_name='My music',
                         discord_idle_details='Looking for music',discord_idle_state='{status}'))
    for status in ('Stopped','Paused'):
        payload=discord.activity({'track':item,'status':status})
        assert payload=={'type':0,'name':'My music','details':'Looking for music','state':status}
    discord.settings['discord_idle']=False
    assert discord.activity({'track':None,'status':'Stopped'}) is None


def test_old_shortcuts_migrate_without_collisions(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    old=dict(config.DEFAULTS,key_actions='a',key_next='>',key_previous='<')
    for key in list(old):
        if key.startswith('key_') and key not in ('key_play_pause','key_next','key_previous','key_search','key_settings','key_queue','key_lyrics','key_visualizer','key_actions'): old.pop(key)
    config.write_json(tmp_path/'settings.json',old)
    result=config.load()
    assert [result[k] for k in ('key_actions','key_enqueue','key_next','key_previous','key_restart')]==['o','a','n','p','r']
    old['key_lyrics']='r'
    config.write_json(tmp_path/'settings.json',old)
    result=config.load()
    assert result['key_lyrics']=='r' and result['key_restart']!='r'
    assert config.import_settings(tmp_path/'settings.json')==result


def test_cinema_search_selection_overrides_queue_panel_focus():
    ui=make_ui(32,110,'cinema');ui.running=True
    ui.settings['dock_cinema']='queue';ui.workspace_focus='queue'
    wrong=dict(ui.rows[0],title='Wrong song')
    ui.player.queue.items=[wrong]
    selected=ui.rows[0]
    answers=iter([0,1,None]);ui.menu=lambda *a,**k:next(answers)
    ui.player.lock=__import__('threading').RLock()
    ui.search_results([selected])
    assert ui.player.queue.add.call_args.args[0]==[selected]


def test_custom_browse_without_song_panel_still_shows_results():
    ui=make_ui(32,110,'library');ui.running=True
    ui.settings['dock_browse']='track'
    answers=iter([0,0]);ui.menu=lambda *a,**k:next(answers)
    selected=ui.rows[0]
    ui.search_results([selected])
    ui.player.play_items.assert_called_once_with([selected])


def test_playback_shortcuts_dispatch_to_expected_actions():
    ui=make_ui(32,110,'library');ui.running=True
    ui.poll=Mock();ui.draw=Mock()
    ui.player.lock=__import__('threading').RLock()
    keys=iter(['a','N','n','p','r','q'])
    ui.key=lambda:next(keys)
    ui.run()
    assert [call.kwargs['next'] for call in ui.player.queue.add.call_args_list]==[False,True]
    ui.player.next.assert_called_once()
    ui.player.previous.assert_called_once()
    ui.player.seek.assert_called_once_with(0,absolute=True)
