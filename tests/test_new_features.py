import threading
from unittest.mock import Mock,patch
import pytest
from tmusic import browser_login,config,lyrics,matching
from tmusic.downloads import Downloads,library
from tmusic.service import Service,track
from tmusic.integrations import Discord


def song():
    return track({'videoId':'abc','title':'Song','artists':[{'name':'Artist'}],'duration':'3:20'})


def test_lyrics_match_video_metadata():
    record={'trackName':'Song','artistName':'Artist','duration':200,'syncedLyrics':'[00:01]hello'}
    assert matching.best_match([record],'Song (Official Video)','Artist, Guest',201)==record
    assert matching.best_match([record|{'duration':260}],'Song','Artist',200) is None
    assert matching.best_match([record|{'trackName':'Song (Live)'}],'Song','Artist',200) is None


def test_browser_login_automatically_connects():
    service=Mock(settings=dict(config.DEFAULTS))
    service.connect_browser.side_effect=[ValueError('not signed in'), 'Connected']
    cancel=Mock();cancel.is_set.return_value=False
    with patch.object(browser_login,'detect',return_value=('firefox',None)),patch.object(browser_login.webbrowser,'open',return_value=True):
        assert browser_login.sign_in(service,cancel)=='Connected'
    assert service.connect_browser.call_count==2
    cancel.wait.assert_called_once_with(2)


def test_browser_login_cancelled():
    cancel=threading.Event();cancel.set()
    service=Mock(settings=dict(config.DEFAULTS))
    with patch.object(browser_login,'detect',return_value=('firefox',None)),patch.object(browser_login.webbrowser,'open',return_value=True):
        with pytest.raises(InterruptedError): browser_login.sign_in(service,cancel)
    service.connect_browser.assert_not_called()


def test_offline_download_roundtrip_and_cancel(tmp_path):
    settings=dict(config.DEFAULTS,download_folder=str(tmp_path))
    service=Mock(settings=settings)
    service.resolve.return_value={'url':'https://example.test/music','ext':'webm'}
    service.get_lyrics.return_value=lyrics.parse_lrc('[00:01.00]hello')
    response=Mock(headers={'Content-Length':'5'})
    response.iter_content.return_value=[b'music']
    response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    manager=Downloads(service)
    job={'state':'Queued','cancel':threading.Event(),'bytes':0,'total':0}
    try:
        with patch('tmusic.downloads.requests.get',return_value=response): manager.download(song(),job)
        assert job['state']=='Complete'
        saved=library(settings)
        assert len(saved)==1
        offline=Service(settings|{'offline':True})
        with patch('tmusic.service.requests.get',side_effect=AssertionError('offline made network request')):
            assert offline.resolve(song())['url']==saved[0]['path']
            assert offline.get_lyrics(saved[0]).lines[0].text=='hello'
        job['cancel'].set();manager.download(song(),job)
        assert job['state']=='Cancelled'
    finally: manager.close()


def test_incomplete_download_never_enters_library(tmp_path):
    service=Mock(settings=dict(config.DEFAULTS,download_folder=str(tmp_path)))
    service.resolve.return_value={'url':'https://example.test/music','ext':'webm'}
    response=Mock(headers={'Content-Length':'20'})
    response.iter_content.return_value=[b'short']
    response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    manager=Downloads(service)
    job={'state':'Queued','cancel':threading.Event(),'bytes':0,'total':0}
    try:
        with patch('tmusic.downloads.requests.get',return_value=response):manager.download(song(),job)
        assert 'incomplete' in job['state']
        assert not library(service.settings)
        assert not list(tmp_path.glob('*.part'))
    finally:manager.close()


def test_discord_custom_text_and_reconnect():
    settings=dict(config.DEFAULTS,discord=True,discord_name='my music',discord_state='{artist} / {status}')
    discord=Discord(settings)
    client=Mock()
    state=dict(track=song(),status='Playing',position=0,duration=200,speed=1)
    with patch('tmusic.discord_rpc.sockets',return_value=['test']),patch('tmusic.discord_rpc.Connection',return_value=client):
        discord.update(state)
        payload=client.update.call_args.args[0]
        assert payload['name']=='my music' and payload['state']=='Artist / Playing' and payload['type']==2
        discord.update(state)
        assert client.update.call_count==1
        settings['discord_name']='new name'
        discord.update(state)
        assert client.update.call_args.args[0]['name']=='new name'
        settings['discord']=False
        discord.update(state)
        assert client.update.call_args.args==(None,)


def test_resolved_stream_reused():
    service=Service(dict(config.DEFAULTS))
    service._resolve=Mock(return_value={'url':'test'})
    assert service.resolve(song())==service.resolve(song())
    service._resolve.assert_called_once()
    service.forget(song());service.resolve(song())
    assert service._resolve.call_count==2


def test_slow_worker_does_not_hold_process_open():
    import subprocess,sys
    code='from tmusic.workers import WorkerPool; import time; p=WorkerPool(); p.submit(time.sleep,30); p.shutdown(wait=False,cancel_futures=True)'
    subprocess.run([sys.executable,'-c',code],timeout=3,check=True)
