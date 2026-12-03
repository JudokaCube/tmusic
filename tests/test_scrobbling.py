import hashlib
import queue
from unittest.mock import Mock, patch

import pytest
from tmusic import config
from tmusic.integrations import Scrobbler, Integrations
from tmusic.player import Player


ITEM = dict(id='test', title='Song', artist='Artist', album='Album', duration=200)


def test_lastfm_connection_enables_scrobbling_only_after_keyring_save():
    settings = dict(config.DEFAULTS)
    scrobbler = Scrobbler(settings)
    scrobbler.lastfm = Mock(return_value={'session': {'key': 'session', 'name': 'listener'}})
    with patch('tmusic.integrations.secret', side_effect=RuntimeError('keyring locked')), patch('tmusic.integrations.config.save') as save:
        with pytest.raises(RuntimeError): scrobbler.finish_lastfm('token')
        assert not settings['lastfm']
        save.assert_not_called()
    with patch('tmusic.integrations.secret') as secret, patch('tmusic.integrations.config.save') as save:
        assert scrobbler.finish_lastfm('token') == 'Connected to Last.fm as listener'
        secret.assert_called_once_with('lastfm_session', 'session')
        assert settings['lastfm']
        save.assert_called_once_with(settings)


def test_lastfm_signed_request_and_api_error():
    settings = dict(config.DEFAULTS, lastfm_api_key='api', lastfm_api_secret='secret')
    scrobbler = Scrobbler(settings)
    response = Mock(); response.json.return_value = {'token': 'token'}
    with patch('tmusic.integrations.requests.post', return_value=response) as post:
        assert scrobbler.lastfm('auth.getToken') == {'token': 'token'}
        params = post.call_args.kwargs['data']
        assert params['api_sig'] == hashlib.md5(b'api_keyapimethodauth.getTokensecret').hexdigest()
        assert params['format'] == 'json'
        response.json.return_value = {'error': 9, 'message': 'Invalid session key'}
        with pytest.raises(ValueError, match='Invalid session'): scrobbler.lastfm('track.scrobble')


def test_listenbrainz_failure_does_not_block_lastfm():
    scrobbler = Scrobbler(dict(config.DEFAULTS, lastfm=True, listenbrainz=True))
    scrobbler.listenbrainz = Mock(side_effect=RuntimeError('Unavailable'))
    scrobbler.lastfm = Mock(return_value={})
    with patch('tmusic.integrations.secret', return_value='session'):
        scrobbler.submit(ITEM, 123)
    scrobbler.lastfm.assert_called_once_with('track.scrobble', sk='session', artist='Artist', track='Song', album='Album', duration=200, timestamp=123)
    assert scrobbler.messages['Last.fm'] == 'Scrobbled'
    assert scrobbler.messages['ListenBrainz'] == 'Unavailable'


def test_ignored_scrobble_is_reported_and_offline_makes_no_request():
    scrobbler = Scrobbler(dict(config.DEFAULTS, lastfm=True))
    scrobbler.lastfm = Mock(return_value={'scrobbles': {'scrobble': {'ignoredMessage': {'code': '1', '#text': 'Artist ignored'}}}})
    with patch('tmusic.integrations.secret', return_value='session'):
        scrobbler.submit(ITEM, 123)
        assert 'Artist ignored' in scrobbler.messages['Last.fm']
        scrobbler.settings['offline'] = True
        scrobbler.submit(ITEM)
        assert scrobbler.lastfm.call_count == 1


def test_now_playing_omits_unknown_duration_and_reports_missing_session():
    scrobbler = Scrobbler(dict(config.DEFAULTS, lastfm=True))
    scrobbler.lastfm = Mock(return_value={})
    with patch('tmusic.integrations.secret', return_value='session'):
        scrobbler.submit(ITEM | {'duration': 0})
    assert 'duration' not in scrobbler.lastfm.call_args.kwargs
    assert scrobbler.lastfm.call_args.args == ('track.updateNowPlaying',)
    with patch('tmusic.integrations.secret', return_value=''):
        scrobbler.submit(ITEM)
    assert 'Connect Last.fm' in scrobbler.messages['Last.fm']


def test_notification_failure_does_not_block_now_playing():
    integration = Integrations.__new__(Integrations)
    integration.settings = dict(config.DEFAULTS, notifications=True)
    integration.scrobbler = Mock()
    with patch('tmusic.integrations.shutil.which', return_value='/bin/notify-send'), patch('tmusic.integrations.subprocess.run', side_effect=OSError):
        integration.track(ITEM)
    integration.scrobbler.submit.assert_called_once_with(ITEM)


@pytest.mark.parametrize('duration,listened,paused,buffering,expected', [
    (30,29,False,False,False), (200,98,False,False,False),
    (200,99,False,False,True), (1000,239,False,False,True),
    (200,99,True,False,False), (200,99,False,True,False),
])
def test_scrobble_threshold_counts_playback(duration,listened,paused,buffering,expected,tmp_path,monkeypatch):
    monkeypatch.setattr(config,'STATE',tmp_path)
    engine = Mock(props={'duration': duration, 'pause': paused, 'paused-for-cache': buffering, 'idle-active': False, 'time-pos': 0}, events=queue.SimpleQueue())
    with patch('tmusic.player.MPV', return_value=engine), patch('tmusic.player.WorkerPool'):
        player = Player(dict(config.DEFAULTS), Mock())
    player.playing_item = ITEM | {'duration': 0}
    player.stopped = False
    player.listened = listened
    player.on_scrobble = Mock()
    player.tick(1)
    assert player.scrobbled is expected
    if expected:
        assert player.pool.submit.call_args.args[1]['duration'] == duration
        player.pool.submit.reset_mock()
        player.tick(1)
        player.pool.submit.assert_not_called()
