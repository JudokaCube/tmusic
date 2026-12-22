import copy
import curses
import socket
from unittest.mock import Mock,patch

import pytest
from tmusic import config,keybindings,desktop,scrobblers
from tmusic.player import Queue
from tmusic.service import Service
from test_ui_layout import make_ui


def test_conflicts_name_the_existing_action():
    with pytest.raises(ValueError,match='already assigned to Next song'):
        config.validate(dict(config.DEFAULTS,key_enqueue='n'))
    with pytest.raises(ValueError,match='already assigned to Play / pause'):
        config.validate(dict(config.DEFAULTS,key_next='Space'))


def test_custom_keys_survive_save_load(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    settings=dict(config.DEFAULTS,key_next='>',key_next_alt='',key_play_pause='Ctrl+P',key_previous='ñ',key_remove='F9')
    config.save(settings)
    assert config.load()==settings
    assert keybindings.action_for(settings,'\x10')=='play_pause'
    assert keybindings.action_for(settings,'ñ')=='previous'
    assert keybindings.action_for(settings,curses.KEY_F9)=='remove'
    assert keybindings.action_for(settings,'\r')=='open'


def test_named_control_conflicts_and_unbinding():
    with pytest.raises(ValueError,match='Next panel'):
        config.validate(dict(config.DEFAULTS,key_next='Ctrl+I'))
    result=config.validate(dict(config.DEFAULTS,key_next='',key_previous=''))
    assert keybindings.action_for(result,None) is None


def test_bar_escapes_song_markup_and_formats_placeholders():
    status={'track':{'title':'<song>','artist':'a & b'},'status':'Playing','position':50,'duration':100,'queue_length':3}
    result=desktop.payload(dict(config.DEFAULTS,bar_display='text'),status)
    assert '&lt;song&gt;' in result['text'] and 'a &amp; b' in result['text']
    assert '<song>' in result['plain'] and result['percentage']==50
    assert 'Queue: 3' in result['tooltip']
    assert desktop.payload(dict(config.DEFAULTS,bar_hide_idle=True),{'status':'Paused'})['text']==''
    assert desktop.payload(dict(config.DEFAULTS,bar_enabled=False),status)['text']==''


def test_bar_does_not_execute_format_expressions():
    assert desktop.format_text('{title.__class__} {title}',{'title':'a'})=='{title.__class__} a'


def test_keyboard_preview_fits_tiny_and_large_screens():
    for h,w in ((1,1),(10,35),(24,80),(32,110)):
        ui=make_ui(h,w,'library');ui.running=True;ui.poll=Mock();ui.key=Mock(return_value='\x1b')
        with patch('curses.has_colors',return_value=False): keybindings.edit(ui)
        for y,x,text,*_ in ui.screen.writes:
            assert 0<=y<h-1 and 0<=x<w-1


def test_background_and_full_quit_are_separate_actions():
    ui=make_ui(32,110,'library');ui.running=True
    assert ui.dispatch_key('q') and ui.running is False and not ui.quit_fully
    ui.running=True
    assert ui.dispatch_key('Q') and ui.quit_fully


def test_playlist_shortcuts_choose_queue_or_playlist():
    ui=make_ui(32,110,'library');ui.actions=Mock()
    ui.dispatch_key(curses.KEY_DC)
    ui.actions.assert_called_with('Remove from this playlist')
    ui.workspace_focus='queue';ui.dispatch_key('[')
    ui.actions.assert_called_with('Move up in queue')


def test_shuffle_finishes_without_repeat():
    queue=Queue([{'id':str(i)} for i in range(5)])
    played=[]
    while (index:=queue.candidate(shuffle=True)) is not None:
        assert index not in played
        played.append(index);queue.select(index)
    assert len(played)==5
    assert queue.candidate(repeat='all',shuffle=True) is not None


def test_pano_automatic_start_does_not_raise_running_window():
    manager=scrobblers.ExternalScrobbler(dict(config.DEFAULTS,external_scrobbler='pano'))
    with patch.object(scrobblers,'executable',return_value='/pano'),patch.object(scrobblers,'pano_running',return_value=True),patch.object(scrobblers.subprocess,'Popen') as launch:
        manager.update();launch.assert_not_called()
        assert manager.message=='Pano is already running'


def test_pano_background_start_is_minimized_and_manual_open_is_not():
    manager=scrobblers.ExternalScrobbler(dict(config.DEFAULTS,external_scrobbler='pano'))
    process=Mock();process.poll.return_value=None
    with patch.object(scrobblers,'executable',return_value='/pano'),patch.object(scrobblers,'pano_running',return_value=False),patch.object(scrobblers.subprocess,'Popen',return_value=process) as launch:
        manager.update();assert launch.call_args.args[0]==['/pano','--minimized']
        manager.open('pano',background=True);assert launch.call_count==1
        manager.open('pano');assert launch.call_args.args[0]==['/pano']


def test_failed_periodic_renewal_preserves_saved_account(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS))
    auth={'cookie':'private-test-cookie','authorization':'test'}
    config.write_json(service.account_path/'auth.json',auth)
    config.write_json(service.account_path/'browser.json',{'browser':'firefox','channelHandle':'@test'})
    service.connect_browser=Mock(side_effect=ValueError('Browser unavailable'))
    service.renew_session();service.renew_session()
    assert service.connect_browser.call_count==1
    assert config.read_json(service.account_path/'auth.json',{})==auth
    assert not service.refresh_attempts  # Proactive failure must not block 401 recovery.


def test_rotated_browser_cookies_are_saved_and_logout_is_respected(tmp_path,monkeypatch):
    import requests
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS))
    auth={'cookie':'__Secure-3PAPISID=test; __Secure-3PSIDTS=old','authorization':'test'}
    path=service.account_path/'auth.json';config.write_json(path,auth)
    api=Mock();api.base_headers=dict(auth);api._session=requests.Session()
    with patch('ytmusicapi.YTMusic',return_value=api): service.api()
    response=requests.Response();response.status_code=200
    response.cookies.set('__Secure-3PSIDTS','new',domain='.youtube.com',path='/')
    hook=api._session.hooks['response'][0];hook(response)
    assert '__Secure-3PSIDTS=new' in config.read_json(path,{})['cookie']
    service.logout();hook(response)
    assert not path.exists()


def test_untagged_local_audio_retains_duration(tmp_path):
    import wave
    with wave.open(str(tmp_path/'untagged.wav'),'wb') as audio:
        audio.setparams((1,2,8000,0,'NONE','not compressed'));audio.writeframes(b'\0\0'*8000)
    items=Service(dict(config.DEFAULTS)).local_files(tmp_path)
    assert len(items)==1 and items[0]['duration']==1


def test_playlist_removal_keeps_the_captured_row_and_view():
    from concurrent.futures import Future
    ui=make_ui(32,110,'library');ui.context={'title':'List','browse_id':'VLlist','raw':{}}
    ui.rows=[{'id':str(i),'title':str(i),'kind':'songs','raw':{'setVideoId':str(i)}} for i in range(3)]
    ui.index=0;ui.confirm=Mock(return_value=True);callbacks=[]
    def background(task,callback):
        ui.job=(Future(),callback);callbacks.append(callback)
    ui.background=background
    ui.actions('Remove from this playlist');ui.index=2
    callbacks[0](None)
    assert [row['id'] for row in ui.rows]==['1','2'] and ui.index==1
    ui.job[0].set_result(None)
    ui.actions('Remove from this playlist')
    ui.context=None;ui.rows=[{'id':'other'}];callbacks[1](None)
    assert ui.rows==[{'id':'other'}]


def test_alt_and_ctrl_terminal_aliases_are_unambiguous():
    assert keybindings.decode('Alt+ñ')==('alt','ñ')
    assert keybindings.decode('Ctrl+M')==keybindings.decode('Enter')
    assert keybindings.decode('Ctrl+H')==keybindings.decode('Backspace')
    with pytest.raises(ValueError):keybindings.decode('Ctrl+ñ')


def test_bar_metadata_is_not_reinterpreted_as_placeholders():
    assert desktop.format_text('{title} {artist}',{'title':'{artist}','artist':'name'})=='{artist} name'
    result=desktop.payload(dict(config.DEFAULTS,bar_max_length=8),{'track':{'title':'long song'},'status':'Playing'},'||||')
    assert len(result['plain'])<=8


def test_noctalia_install_places_widget_once(tmp_path,monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path))
    calls=[]
    def command(*args):
        calls.append(args)
        if args==('config-get','bar'):
            return 'order=["main"]\n[main]\nend=["clock"]'
        return ''
    monkeypatch.setattr(desktop,'noctalia_command',command)
    desktop.install_noctalia()
    assert ('config-set','bar."main".end','["tmusic/player:player", "clock"]') in calls
    monkeypatch.setattr(desktop,'noctalia_command',lambda *args: 'order=["main"]\n[main]\nend=["tmusic/player:player","clock"]' if args==('config-get','bar') else calls.append(args))
    calls.clear();desktop.install_noctalia()
    assert not any(args[0]=='config-set' for args in calls)


def test_waybar_keeps_stream_alive_and_uses_absolute_launcher():
    module=desktop.waybar_config()['custom/tmusic']
    assert module['exec-on-event'] is False
    assert module['restart-interval']>0
    assert module['exec'].startswith('/')


def test_keyboard_caps_do_not_overlap():
    ui=make_ui(40,120,'library')
    with patch('curses.has_colors',return_value=False):
        _,hits=keybindings.draw_keyboard(ui,keybindings.LAYOUTS['qwerty'],False,{},4)
    for i,(y,x,key,width) in enumerate(hits):
        for yy,xx,other,ww in hits[i+1:]:
            assert y+3<=yy or yy+3<=y or x+width<=xx or xx+ww<=x,(key,other)


def test_bar_icon_default_and_optional_text():
    status={'track':{'title':'Song','artist':'Artist'},'status':'Playing','volume':42}
    result=desktop.payload(config.DEFAULTS,status)
    assert result['text']=='♫' and result['glyph']=='music' and result['visible']
    assert result['title']=='Song' and result['connected']
    assert desktop.payload(dict(config.DEFAULTS,bar_display='both'),status)['text'].startswith('♫ ')
    assert 'Song' in desktop.payload(dict(config.DEFAULTS,bar_display='text'),status)['text']
    assert config.DEFAULTS['bar_right']=='menu'


@pytest.mark.parametrize('error',[ConnectionResetError(),TimeoutError(),ValueError('bad json'),RuntimeError('spectrum unavailable')])
def test_bar_recovers_metadata_when_spectrum_request_fails(error):
    from tmusic.bar_client import snapshot
    with patch('tmusic.bar_client.request',side_effect=[error,{'status':'Playing','track':{'title':'Still playing'}}]):
        result=snapshot(config.DEFAULTS)
    assert result['title']=='Still playing' and result['alt']=='playing'


def test_bar_recovers_after_player_disconnect():
    from tmusic.bar_client import snapshot
    with patch('tmusic.bar_client.request',side_effect=ConnectionRefusedError()):
        assert snapshot(config.DEFAULTS)['connected'] is False
    with patch('tmusic.bar_client.request',return_value=desktop.payload(config.DEFAULTS,{'status':'Playing'})):
        assert snapshot(config.DEFAULTS)['connected'] is True


def test_waybar_exports_menu_with_matching_actions(tmp_path):
    import json
    from xml.etree import ElementTree as ET
    path=tmp_path/'bar.json'
    desktop.export_waybar(path,config.DEFAULTS)
    module=json.loads(path.read_text())['custom/tmusic']
    assert module['menu']=='on-click-right' and 'on-click-right' not in module
    tree=ET.parse(module['menu-file'])
    ids={node.attrib['id'] for node in tree.findall('.//object') if node.attrib.get('class')=='GtkMenuItem'}
    assert ids==set(module['menu-actions'])
    assert {'pause','play','show','quit','next'}<=ids


def test_terminal_attachment_forces_full_repaint():
    import os
    from tmusic.terminal import prepare_screen
    screen=Mock()
    with patch('tmusic.terminal.os.get_terminal_size',return_value=os.terminal_size((100,30))),patch('tmusic.terminal.curses.resizeterm') as resize:
        prepare_screen(screen)
    resize.assert_called_once_with(30,100)
    screen.clearok.assert_called_once_with(True)
    screen.touchwin.assert_called_once()
    screen.refresh.assert_called_once()


@pytest.mark.parametrize('layout',list(keybindings.LAYOUTS))
@pytest.mark.parametrize('layer',['base','shift','ctrl','alt'])
@pytest.mark.parametrize('width',[79,100,104,180])
def test_keyboard_layers_center_and_fit(layout,layer,width):
    ui=make_ui(40,width,'library');ui.settings['keyboard_layout']=layout
    with patch('curses.has_colors',return_value=False):
        _,hits=keybindings.draw_keyboard(ui,keybindings.LAYOUTS[layout],layer,{},4)
    caps=[(x,len(text)) for y,x,text in ui.screen.writes if text.startswith('╭')]
    left=min(x for x,w in caps);right=max(x+w for x,w in caps)
    assert abs(left-(width-right))<=2
    for y,x,key,w in hits:
        if not key.startswith('@'): keybindings.decode(key)
    for i,(y,x,key,w) in enumerate(hits):
        for yy,xx,other,ww in hits[i+1:]:
            assert y+3<=yy or yy+3<=y or x+w<=xx or xx+ww<=x


def test_keyboard_shift_maps_punctuation_and_layouts():
    assert keybindings.key_layer('/','shift','qwerty')=='?'
    assert keybindings.key_layer('3','shift','spanish')=='·'
    assert keybindings.key_layer('é','shift','azerty')=='2'
    assert keybindings.key_layer('ß','shift','qwertz')=='?'
    assert keybindings.key_layer('c','ctrl','qwerty') is None
    assert keybindings.key_layer('q','ctrl','qwerty')=='Ctrl+Q'


def test_disconnected_widget_is_hidden():
    from tmusic.bar_client import snapshot
    with patch('tmusic.bar_client.request',side_effect=RuntimeError('tmusic is not running')):
        result=snapshot(config.DEFAULTS)
    assert result['visible'] is False and result['text']==''
    assert config.DEFAULTS['tray_enabled'] is True
    assert config.DEFAULTS['tray_left']=='show'


def test_tray_identity_and_custom_controls():
    from tmusic.tray import Item
    player=Mock();player.settings=dict(config.DEFAULTS,tray_left='next',tray_tooltip='{title}: {status}')
    player.status.return_value={'status':'Playing','track':{'title':'Song'}}
    item=Item(player)
    assert item.Title=='tmusic'
    assert item.ToolTip[3]=='Song: Playing'
    item.Activate(0,0);player.desktop_action.assert_called_once_with('next')
    player.desktop_action.reset_mock()
    item.Scroll(1,'horizontal');player.desktop_action.assert_not_called()


def test_keyboard_enter_records_key_and_reports_conflict():
    ui=make_ui(28,110,'library');ui.running=True;ui.poll=Mock();ui.draw=Mock()
    ui.apply_settings=Mock(side_effect=ValueError('n is already assigned to Next song'))
    ui.message=Mock()
    keys=iter(['\n','n','\x1b']);ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):keybindings.edit(ui)
    ui.apply_settings.assert_called_once_with({'key_play_pause':'n'})
    assert 'Next song' in ui.message.call_args.args[1]


def test_keyboard_capture_ignores_resize_and_can_cancel():
    ui=make_ui(28,110,'library');ui.running=True;ui.draw=Mock();ui.apply_settings=Mock()
    keys=iter([None,curses.KEY_RESIZE,curses.KEY_MOUSE,'\x1b']);ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):keybindings.capture(ui,'next')
    ui.apply_settings.assert_not_called()


def test_keyboard_named_editor_can_unbind():
    ui=make_ui(28,110,'library');ui.running=True;ui.poll=Mock();ui.prompt=Mock(return_value='')
    ui.apply_settings=Mock();keys=iter([curses.KEY_F6,'\x1b']);ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):keybindings.edit(ui)
    ui.apply_settings.assert_called_once_with({'key_play_pause':''})
