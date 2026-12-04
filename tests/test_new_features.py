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
    service.connect_browser.side_effect=[browser_login.SessionNotReady('not signed in'), 'Connected']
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


def test_discord_refresh_detects_closed_client():
    settings=dict(config.DEFAULTS,discord=True)
    discord=Discord(settings)
    client=Mock()
    state=dict(track=song(),status='Playing',position=0,duration=200,speed=1)
    with patch('tmusic.discord_rpc.sockets',return_value=['test']),patch('tmusic.discord_rpc.Connection',return_value=client):
        discord.update(state)
        discord.last_sent-=16
        client.update.side_effect=ConnectionError()
        discord.update(state)
        assert not discord.clients
        discord.last_scan-=6
        client.update.side_effect=None
        discord.update(state)
        assert discord.clients
        assert 'Activity accepted' in discord.message


def test_discord_preview_without_music_and_expiry():
    discord=Discord(dict(config.DEFAULTS,discord=True,discord_idle=False))
    stopped=dict(track=None,status='Stopped')
    assert discord.activity(stopped) is None
    discord.preview()
    assert discord.activity(stopped)['details']=='tmusic connection test'
    discord.preview_until=0
    assert discord.activity(stopped) is None


def test_esc_restores_results_and_cancels_stale_request():
    from tmusic.ui import UI
    ui=UI.__new__(UI)
    ui.section='Search';ui.rows=[song()];ui.index=0;ui.context=None;ui.back_stack=[]
    ui.remember_view()
    ui.section='Downloads';ui.rows=[];ui.marked={0};ui.focus='navigation'
    future=Mock();ui.job=(future,Mock())
    ui.go_back()
    future.cancel.assert_called_once()
    assert ui.job is None and ui.section=='Search' and ui.rows==[song()] and not ui.marked


def test_discord_rejects_empty_activity_ack():
    from tmusic.discord_rpc import Connection
    connection=Connection.__new__(Connection)
    connection.send=Mock()
    def reply():return {'nonce':connection.send.call_args.args[1]['nonce'],'data':None}
    connection.receive=reply
    with pytest.raises(RuntimeError,match='without an activity'): connection.update({'type':2})
    assert connection.update(None) is None


def test_custom_shortcut_keeps_preferences_and_unbinds_new_conflict(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    config.write_json(tmp_path/'settings.json',{'key_next':'g','volume':42,'discord':True})
    settings=config.load()
    assert settings['key_next']=='g'
    assert settings['key_discord']==''
    assert settings['volume']==42 and settings['discord']


def test_switching_track_cancels_queued_work_without_stopping_audio():
    from concurrent.futures import Future
    from tmusic.player import Player,Queue
    player=Player.__new__(Player)
    player.lock=threading.RLock();player.queue=Queue([song(),song()|{'id':'next'}],0)
    pending=Future();player.loading=(0,pending,0);player.generation=0;player.stopped=False
    player.cancel_fade=Mock();player.invalidate=Mock();player.engine=Mock()
    player.service=Mock();player.audio_pool=Mock()
    player.play(1)
    assert pending.cancelled()
    player.engine.command.assert_not_called()
    assert not player.stopped and player.queue.current['id']=='next'


def test_firefox_uses_default_profile_not_last_modified(tmp_path,monkeypatch):
    monkeypatch.setattr(browser_login.Path,'home',lambda:tmp_path)
    root=tmp_path/'.config/mozilla/firefox';root.mkdir(parents=True)
    (root/'default-profile').mkdir()
    (root/'profiles.ini').write_text('[InstallABC]\nDefault=default-profile\n[Profile1]\nName=other\nPath=other\n')
    assert browser_login.firefox_profile()==str(root/'default-profile')


def test_public_resolver_precedes_slow_account_fallback(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS))
    service.account_path.mkdir(parents=True)
    (service.account_path/'cookies.txt').touch()
    extractor=Mock()
    extractor.__enter__=Mock(return_value=extractor);extractor.__exit__=Mock(return_value=False)
    extractor.extract_info.return_value={'url':'https://example.test/audio','ext':'webm'}
    response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
    with patch('yt_dlp.YoutubeDL',return_value=extractor) as factory,patch('tmusic.service.requests.get',return_value=response):
        assert service._resolve(song())['ext']=='webm'
    options=factory.call_args.args[0]
    assert options['extractor_args']['youtube']['player_client']==['visionos']
    assert 'cookiefile' not in options and options['extractor_retries']==0
    response.raise_for_status.assert_called_once()


def test_real_firefox_cookie_reader_scopes_api_header(tmp_path,monkeypatch):
    import sqlite3,time
    monkeypatch.setattr(config,'ROOT',tmp_path/'config')
    profile=tmp_path/'firefox';profile.mkdir()
    with sqlite3.connect(profile/'cookies.sqlite') as db:
        db.execute('CREATE TABLE moz_cookies (host TEXT,name TEXT,value TEXT,path TEXT,expiry INTEGER,isSecure INTEGER)')
        expiry=int(time.time())+3600
        db.executemany('INSERT INTO moz_cookies VALUES (?,?,?,?,?,?)',[
            ('.youtube.com','__Secure-3PAPISID','test-session','/',expiry,1),
            ('.youtube.com','ST-large','x'*250000,'/unrelated-path',expiry,1),
            ('.example.com','private','must-not-export','/',expiry,1),
            ('.youtube.com','expired','must-not-export','/',1,1),
        ])
    service=Service(dict(config.DEFAULTS))
    with patch('ytmusicapi.YTMusic') as api:
        api.return_value.get_account_info.return_value={'accountName':'Test'}
        assert service.connect_browser('firefox',str(profile))=='Connected Test'
        headers=api.call_args.args[0]
        assert headers['cookie']=='__Secure-3PAPISID=test-session'
    saved=config.read_json(service.account_path/'auth.json',{})
    assert saved['cookie']==headers['cookie']
    cookie_file=service.account_path/'cookies.txt'
    assert 'must-not-export' not in cookie_file.read_text()
    assert cookie_file.stat().st_mode&0o777==0o600


def test_programming_error_is_not_hidden_as_waiting_for_login():
    service=Mock(settings=dict(config.DEFAULTS))
    service.connect_browser.side_effect=AttributeError('sensitive details must not be shown')
    with patch.object(browser_login,'detect',return_value=('firefox',None)),patch.object(browser_login.webbrowser,'open',return_value=True):
        with pytest.raises(ValueError,match='AttributeError') as error:
            browser_login.sign_in(service)
    assert 'sensitive' not in str(error.value)
    service.connect_browser.assert_called_once()


@pytest.mark.parametrize('author,expected',[
    ([{'name':'Creator','id':'UC1'}],'Creator'),
    ({'name':'Creator'},'Creator'),
    ({'runs':[{'text':'Creator'}]},'Creator'),
    ('Creator','Creator'),
    ([{'name':'One'},{'name':'Two'}],'One, Two'),
    (None,''),
])
def test_playlist_creator_metadata(author,expected):
    assert track({'title':'Playlist','author':author})['artist']==expected


def test_oauth_polls_until_approved_and_saves_privately(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS,oauth_client_id='test',oauth_client_secret='test'))
    credentials=Mock()
    credentials.get_code.return_value={'device_code':'device','user_code':'ABCD','verification_url':'https://google.com/device','interval':1,'expires_in':600}
    credentials.token_from_code.side_effect=[{'error':'authorization_pending'},{'error':'slow_down'},
        {'access_token':'access','refresh_token':'refresh','scope':'scope','token_type':'Bearer','expires_in':3600}]
    cancel=Mock();cancel.is_set.return_value=False;cancel.wait.return_value=False
    progress=Mock()
    with patch('ytmusicapi.OAuthCredentials',return_value=credentials),patch('tmusic.service.webbrowser.open') as browser:
        assert service.oauth(cancel,progress)=='Google account connected'
    assert browser.call_args.args[0]=='https://google.com/device?user_code=ABCD'
    assert [c.args[0] for c in cancel.wait.call_args_list]==[1,1,6]
    auth=service.account_path/'auth.json'
    assert config.read_json(auth,{})['refresh_token']=='refresh'
    assert auth.stat().st_mode & 0o777 == 0o600
    assert service.auth_generation==1


@pytest.mark.parametrize('error',['access_denied','expired_token','invalid_client'])
def test_oauth_error_keeps_current_account(tmp_path,monkeypatch,error):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS,oauth_client_id='test',oauth_client_secret='test'))
    config.write_json(service.account_path/'auth.json',{'existing':'session'})
    credentials=Mock()
    credentials.get_code.return_value={'device_code':'device','user_code':'ABCD','verification_url':'https://google.com/device'}
    credentials.token_from_code.return_value={'error':error}
    cancel=Mock();cancel.is_set.return_value=False;cancel.wait.return_value=False
    with patch('ytmusicapi.OAuthCredentials',return_value=credentials),patch('tmusic.service.webbrowser.open'):
        with pytest.raises(ValueError): service.oauth(cancel,Mock())
    assert config.read_json(service.account_path/'auth.json',{})=={'existing':'session'}


def test_oauth_cancel_and_missing_credentials(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    service=Service(dict(config.DEFAULTS))
    with pytest.raises(ValueError,match='OAuth needs'): service.oauth()
    service.settings.update(oauth_client_id='test',oauth_client_secret='test')
    cancel=threading.Event();cancel.set()
    with patch('ytmusicapi.OAuthCredentials') as credentials:
        with pytest.raises(InterruptedError): service.oauth(cancel)
    credentials.assert_not_called()
    assert not service.connected()


def test_unicode_column_padding():
    from tmusic.rendering import pad_text,width
    for value in ['普通话','cafe\u0301','artist']:
        result=pad_text(value,12)
        assert sum(width(c) for c in result)==12


@pytest.mark.parametrize('duration',['unknown',float('nan'),-1,{'text':'3:20'}])
def test_track_handles_unusable_duration_and_partial_thumbnail(duration):
    item=track({'title':{'runs':[{'text':'Song'}]},'artists':[{'name':'Artist'}],
                'album':{'text':'Album'},'duration_seconds':duration,'thumbnails':[{},None,{'url':'art'}]})
    assert item['title']=='Song' and item['album']=='Album'
    assert item['duration']==0 and item['art']=='art'
