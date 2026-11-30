"""Session renewal must preserve account identity and avoid repeating edits."""
from unittest.mock import Mock,patch
import pytest
import requests
from ytmusicapi.exceptions import YTMusicServerError
from tmusic import config
from tmusic.service import Service


@pytest.fixture
def service(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS))
    config.write_json(service.account_path/'auth.json',{'cookie':'__Secure-3PAPISID=original'})
    service.api=Mock(return_value=Mock())
    service.connect_browser=Mock()
    return service


def rejected(): return YTMusicServerError('Server returned HTTP 401: Unauthorized.\nLogin required')


def test_browser_session_renews_once(service):
    api=service.api.return_value
    api.get_library_playlists.side_effect=[rejected(),['playlist']]
    assert service.call('get_library_playlists')==['playlist']
    service.connect_browser.assert_called_once()
    assert service.connect_browser.call_args.kwargs['expected']['cookie'].endswith('original')
    assert api.get_library_playlists.call_count==2


@pytest.mark.parametrize('error',[requests.Timeout(),YTMusicServerError('Server returned HTTP 500: Server Error')])
def test_network_failure_never_reconnects_or_logs_out(service,error):
    service.api.return_value.get_library_playlists.side_effect=error
    with pytest.raises(type(error)):service.call('get_library_playlists')
    service.connect_browser.assert_not_called()
    assert service.connected()


def test_session_recovery_does_not_repeat_edits(service):
    service.api.return_value.add_playlist_items.side_effect=rejected()
    with pytest.raises(ValueError,match='try that action again'): service.call('add_playlist_items','playlist',['song'])
    assert service.api.return_value.add_playlist_items.call_count==1


def test_recovery_failure_keeps_saved_session_and_cools_down(service):
    service.api.return_value.get_library_playlists.side_effect=rejected()
    service.connect_browser.side_effect=ValueError('Browser account changed')
    for _ in range(2):
        with pytest.raises(ValueError):service.call('get_library_playlists')
    service.connect_browser.assert_called_once()
    assert config.read_json(service.account_path/'auth.json',{})['cookie'].endswith('original')


def test_renewal_can_be_disabled(service):
    service.settings['session_reconnect']=False
    service.api.return_value.get_library_playlists.side_effect=rejected()
    with pytest.raises(ValueError):service.call('get_library_playlists')
    service.connect_browser.assert_not_called()


def test_stale_login_cannot_restore_a_disconnected_account(service):
    generation=service.auth_generation
    service.logout()
    # Invoke the real implementation; rejection occurs before reading cookies.
    with pytest.raises(InterruptedError):
        Service.connect_browser(service,guard=('default',generation))
    assert not service.connected()


def test_browser_account_change_is_not_imported(tmp_path,monkeypatch):
    import sqlite3,time
    monkeypatch.setattr(config,'ROOT',tmp_path/'config')
    profile=tmp_path/'firefox';profile.mkdir()
    with sqlite3.connect(profile/'cookies.sqlite') as db:
        db.execute('CREATE TABLE moz_cookies (host TEXT,name TEXT,value TEXT,path TEXT,expiry INTEGER,isSecure INTEGER)')
        db.execute('INSERT INTO moz_cookies VALUES (?,?,?,?,?,?)',('.youtube.com','__Secure-3PAPISID','changed','/',int(time.time())+3600,1))
    service=Service(dict(config.DEFAULTS))
    config.write_json(service.account_path/'auth.json',{'cookie':'original'})
    with patch('ytmusicapi.YTMusic') as api:
        api.return_value.get_account_info.return_value={'accountName':'Other','channelHandle':'@other'}
        with pytest.raises(ValueError,match='Browser account changed'):
            service.connect_browser('firefox',str(profile),expected={'channelHandle':'@original'})
    assert config.read_json(service.account_path/'auth.json',{})=={'cookie':'original'}


def test_mpv_disconnect_releases_waiting_commands():
    import queue,threading
    from tmusic.player import MPV
    engine=MPV.__new__(MPV)
    engine.lock=threading.Lock();engine.events=queue.SimpleQueue()
    waiter=queue.Queue();engine.pending={1:waiter}
    engine.socket=Mock()
    engine.socket.makefile.side_effect=OSError('closed')
    engine._read()
    assert waiter.get_nowait()['error']=='connection closed'
    assert not engine.pending
    assert engine.events.get_nowait()['event']=='disconnected'
