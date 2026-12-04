import hashlib
import threading
import tomllib
from unittest.mock import Mock, patch

import pytest
from tmusic import config, scrobblers
from tmusic.integrations import Scrobbler
from test_ui_layout import make_ui


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'ROOT', tmp_path/'config')
    monkeypatch.setattr(config, 'STATE', tmp_path/'state')
    monkeypatch.setattr(scrobblers.shutil, 'which', lambda _:None)
    monkeypatch.setattr(scrobblers.platform, 'system', lambda:'Linux')
    monkeypatch.setattr(scrobblers.platform, 'machine', lambda:'x86_64')
    return tmp_path


def response(**kwargs):
    result=Mock(**kwargs)
    result.__enter__=Mock(return_value=result)
    result.__exit__=Mock(return_value=False)
    return result


def download_responses(data=b'example executable', **asset_changes):
    asset={'name':'rescrobbled','size':len(data), 'digest':'sha256:'+hashlib.sha256(data).hexdigest(),
           'browser_download_url':'https://github.com/InputUsername/rescrobbled/releases/download/v1/rescrobbled'} | asset_changes
    metadata=response();metadata.json.return_value={'assets':[asset]}
    body=response();body.iter_content.return_value=[data]
    return metadata,body


def test_verified_install_and_reuse(isolated):
    with patch.object(scrobblers.requests, 'get', side_effect=download_responses()) as get:
        command=scrobblers.install('rescrobbled',threading.Event())
        assert scrobblers.app_path('rescrobbled').read_bytes()==b'example executable'
        assert scrobblers.app_path('rescrobbled').stat().st_mode & 0o777==0o700
        assert scrobblers.install('rescrobbled',threading.Event())==command
        assert get.call_count==2
    assert not list(config.STATE.rglob('.download-*'))


@pytest.mark.parametrize('changes', [
    {'digest':'sha256:'+'0'*64}, {'digest':None}, {'size':1}, {'size':scrobblers.MAX_DOWNLOAD+1},
    {'browser_download_url':'https://evil.example/rescrobbled'}, {'name':'wrong-binary'},
])
def test_bad_download_never_becomes_executable(isolated, changes):
    with patch.object(scrobblers.requests,'get',side_effect=download_responses(**changes)):
        with pytest.raises(ValueError):scrobblers.install('rescrobbled',threading.Event())
    assert not scrobblers.app_path('rescrobbled').exists()
    assert not list(config.STATE.rglob('.download-*'))


def test_cancelled_download_leaves_no_install(isolated):
    cancel=threading.Event()
    meta,body=download_responses()
    def chunks(*args):
        cancel.set();yield b'example executable'
    body.iter_content.side_effect=chunks
    with patch.object(scrobblers.requests,'get',side_effect=[meta,body]):
        assert scrobblers.install('rescrobbled',cancel) is None
    assert not scrobblers.app_path('rescrobbled').exists()
    assert not list(config.STATE.rglob('.download-*'))


def test_architecture_selection(isolated):
    assert scrobblers.asset_name('pano')=='pano-scrobbler-linux-x64.tar.zst'
    with patch.object(scrobblers.platform,'machine',return_value='aarch64'):
        assert scrobblers.asset_name('pano')=='pano-scrobbler-linux-arm64.tar.zst'
        with pytest.raises(ValueError):scrobblers.asset_name('rescrobbled')


def test_private_configuration_and_no_unrelated_overwrites(isolated):
    other=isolated/'config/rescrobbled/config.toml';other.parent.mkdir(parents=True);other.write_text('existing')
    scrobblers.configure_rescrobbled('lastfm',api_key='key',api_secret='secret',session='session')
    root=scrobblers.rescrobbled_root()/'rescrobbled'
    data=tomllib.loads((root/'config.toml').read_text())
    assert data['lastfm-secret']=='secret'
    assert data['player-whitelist']==['^tmusic$',r'^org\.mpris\.MediaPlayer2\.tmusic$']
    assert (root/'session').read_text()=='session'
    assert (root/'config.toml').stat().st_mode & 0o777==0o600
    assert (root/'session').stat().st_mode & 0o777==0o600
    assert other.read_text()=='existing'
    scrobblers.configure_rescrobbled('listenbrainz',token='a"b')
    data=tomllib.loads((root/'config.toml').read_text())
    assert data['listenbrainz-token']=='a"b'
    assert 'lastfm-key' not in data


def test_external_selection_suppresses_builtin_requests():
    settings=dict(config.DEFAULTS,external_scrobbler='pano',lastfm=True,listenbrainz=True)
    client=Scrobbler(settings)
    client.lastfm=Mock();client.listenbrainz=Mock()
    client.submit({'title':'Song','artist':'Artist'},123)
    client.lastfm.assert_not_called();client.listenbrainz.assert_not_called()
    assert config.validate(dict(settings,mpris=False))['mpris'] is True


def test_autostart_launches_once_and_offline_stops_owned_process(isolated):
    settings=dict(config.DEFAULTS,external_scrobbler='rescrobbled')
    scrobblers.configure_rescrobbled('listenbrainz',token='token')
    child=Mock();child.poll.return_value=None
    manager=scrobblers.ExternalScrobbler(settings)
    with patch.object(scrobblers,'executable',return_value='/app/rescrobbled'), patch.object(scrobblers.subprocess,'Popen',return_value=child) as launch:
        manager.update();manager.update()
        launch.assert_called_once()
        assert launch.call_args.kwargs['env']['XDG_CONFIG_HOME']==str(scrobblers.rescrobbled_root())
        assert 'token' not in str(launch.call_args.args)
        settings['offline']=True;manager.update();child.terminate.assert_called_once()
        settings['offline']=False;manager.update();assert launch.call_count==2
        manager.stop()


def test_no_autostart_or_install_on_startup(isolated):
    manager=scrobblers.ExternalScrobbler(dict(config.DEFAULTS,external_scrobbler='pano',scrobbler_autostart=False))
    with patch.object(scrobblers,'install') as install, patch.object(scrobblers.subprocess,'Popen') as launch:
        manager.update();manager.update()
        install.assert_not_called();launch.assert_not_called()


def test_launch_failure_not_retried_every_tick(isolated):
    manager=scrobblers.ExternalScrobbler(dict(config.DEFAULTS,external_scrobbler='pano'))
    with patch.object(manager,'open',side_effect=OSError('failure')) as launch:
        manager.update();manager.update();launch.assert_called_once()
    assert 'Could not open' in manager.message


def test_rescrobbled_setup_cancel_keeps_current_provider():
    ui=make_ui(32,110,'library');ui.menu=Mock(return_value=None);ui.install_scrobbler=Mock()
    ui.setup_rescrobbled()
    ui.install_scrobbler.assert_not_called()
    assert ui.settings['external_scrobbler']=='none'


def test_offline_installer_does_not_download(isolated):
    ui=make_ui(32,110,'library');ui.settings['offline']=True;ui.message=Mock()
    assert ui.install_scrobbler('pano') is False
    ui.player.pool.submit.assert_not_called()


def test_cancelled_install_does_not_select_pano():
    ui=make_ui(32,110,'library');ui.menu=Mock(return_value=0)
    ui.install_scrobbler=Mock(return_value=False);ui.use_external_scrobbler=Mock()
    with patch('tmusic.scrobbling_ui.desktop_dependency',return_value=None):ui.setup_pano()
    ui.use_external_scrobbler.assert_not_called()


def test_manual_open_respects_offline_mode(isolated):
    manager=scrobblers.ExternalScrobbler(dict(config.DEFAULTS,offline=True))
    with patch.object(scrobblers.subprocess,'Popen') as launch:
        with pytest.raises(ValueError,match='Go online'):manager.open('pano')
        launch.assert_not_called()



def test_changed_api_credentials_require_reconnection(isolated):
    ui=make_ui(32,110,'library');ui.settings['lastfm']=True
    ui.apply_settings({'lastfm_api_key':'new-key'})
    assert ui.settings['lastfm'] is False


def test_failed_launch_restores_provider(isolated):
    ui=make_ui(32,110,'library');ui.integrations=Mock()
    ui.integrations.external.lock=threading.RLock()
    ui.integrations.external.open.side_effect=OSError('Launch failed')
    with pytest.raises(OSError):ui.use_external_scrobbler('pano')
    assert ui.settings['external_scrobbler']=='none'


def test_dependency_install_always_restores_terminal():
    ui=make_ui(32,110,'library');ui.configure=Mock();ui.screen=Mock()
    with patch('curses.def_prog_mode'),patch('curses.endwin'),patch('curses.reset_prog_mode') as restore,patch('tmusic.scrobbling_ui.subprocess.run',side_effect=KeyboardInterrupt):
        with pytest.raises(ValueError,match='cancelled'):ui.install_desktop_dependency(['package-manager'])
    restore.assert_called_once();ui.configure.assert_called_once()


def pano_archive(members):
    import io
    import tarfile
    import zstandard
    raw=io.BytesIO()
    with tarfile.open(fileobj=raw,mode='w') as bundle:
        for name,content in members:
            member=tarfile.TarInfo(name);member.size=len(content)
            bundle.addfile(member,io.BytesIO(content))
    return zstandard.ZstdCompressor().compress(raw.getvalue())


def test_pano_portable_install(isolated):
    data=pano_archive([('pano-scrobbler',b'executable'),('lib/runtime.so',b'library')])
    replies=download_responses(data,name='pano-scrobbler-linux-x64.tar.zst',browser_download_url='https://github.com/kawaiiDango/pano-scrobbler/releases/download/448/pano-scrobbler-linux-x64.tar.zst')
    with patch.object(scrobblers.requests,'get',side_effect=replies):
        command=scrobblers.install('pano',threading.Event())
    assert command==str(scrobblers.app_path('pano'))
    assert scrobblers.app_path('pano').read_bytes()==b'executable'
    assert (scrobblers.app_path('pano').parent/'lib/runtime.so').read_bytes()==b'library'
    assert not list(config.STATE.rglob('.unpack-*'))
    assert not list(config.STATE.rglob('.download-*'))


def test_archive_traversal_is_rejected(isolated):
    import tarfile
    data=pano_archive([('../../escape',b'bad')])
    replies=download_responses(data,name='pano-scrobbler-linux-x64.tar.zst',browser_download_url='https://github.com/kawaiiDango/pano-scrobbler/releases/download/448/pano-scrobbler-linux-x64.tar.zst')
    with patch.object(scrobblers.requests,'get',side_effect=replies):
        with pytest.raises(tarfile.FilterError):scrobblers.install('pano',threading.Event())
    assert not scrobblers.app_path('pano').exists()
    assert not list(config.STATE.rglob('escape'))


def test_pano_connection_enables_only_tmusic_and_checks_peer():
    import struct
    probe=Mock()
    probe.__enter__=Mock(return_value=probe);probe.__exit__=Mock(return_value=False)
    probe.getsockopt.return_value=struct.pack('3i',123,scrobblers.os.getuid(),123)
    with patch.object(scrobblers,'executable',return_value='/pano'),patch.object(scrobblers.socket,'socket',return_value=probe),patch.object(scrobblers.subprocess,'run',return_value=Mock(returncode=0)) as run:
        assert 'tmusic enabled' in scrobblers.connect_pano()
    assert [call.args[0] for call in run.call_args_list]==[['/pano','--allowlist','org.mpris.MediaPlayer2.tmusic'],['/pano','--scrobbler-on']]


def test_pano_connection_rejects_another_users_ipc():
    import struct
    probe=Mock();probe.__enter__=Mock(return_value=probe);probe.__exit__=Mock(return_value=False)
    probe.getsockopt.return_value=struct.pack('3i',123,scrobblers.os.getuid()+1,123)
    with patch.object(scrobblers,'executable',return_value='/pano'),patch.object(scrobblers.socket,'socket',return_value=probe),patch.object(scrobblers.subprocess,'run') as run:
        with pytest.raises(ValueError,match='different user'):scrobblers.connect_pano()
        run.assert_not_called()


def test_pano_connection_timeout_does_not_claim_success():
    with patch.object(scrobblers,'executable',return_value='/pano'),patch.object(scrobblers.socket,'socket',side_effect=ConnectionRefusedError):
        with pytest.raises(ValueError,match='not ready'):scrobblers.connect_pano(timeout=0)


def test_pano_repair_refreshes_media_before_and_after_enabling():
    ui=make_ui(32,110,'library');ui.integrations=Mock();ui.message=Mock()
    ui.apply_settings=Mock();ui.background=Mock()
    with patch.object(scrobblers,'connect_pano',return_value='Connected') as connect:
        ui.connect_pano()
        worker,done=ui.background.call_args.args
        result=worker();done(result)
        assert ui.integrations.refresh_media.call_count==2
        connect.assert_called_once()
    ui.apply_settings.assert_called_with({'external_scrobbler':'pano','mpris':True})


def test_desktop_connection_failure_is_retried():
    from tmusic.integrations import Integrations
    integrations=Integrations.__new__(Integrations)
    integrations.settings=dict(config.DEFAULTS)
    integrations.player=Mock();integrations.external=Mock()
    integrations.stop=Mock();integrations.stop.wait.side_effect=[False,False,True]
    integrations.mpris_ready=threading.Event();integrations.mpris_ready.set()
    integrations.mpris_refresh=threading.Event()
    broken=Mock();broken.update.side_effect=RuntimeError('Disconnected')
    replacement=Mock();integrations.mpris=broken;integrations.message=''
    with patch('tmusic.integrations.time.monotonic',side_effect=[100,200,200]),patch('tmusic.mpris.MPRIS',return_value=replacement) as create,patch('tmusic.integrations.diagnostics.record'):
        integrations.run()
    broken.close.assert_called_once()
    create.assert_called_once_with(integrations.player)
    replacement.update.assert_called_once()
    assert integrations.message==''


def test_disconnected_media_bus_is_reported():
    from tmusic.mpris import MPRIS
    media=MPRIS.__new__(MPRIS);media.bus=Mock(connected=False)
    with pytest.raises(RuntimeError,match='closed'):media.update()
