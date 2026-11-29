import json
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from tmusic import config, lyrics
from tmusic.player import Queue
from tmusic.service import track, Service
from tmusic.runtime import validate_queue


def song(name):
    return track({'videoId':name,'title':name,'artists':[{'name':'Artist'}],'duration':'3:45'})


def test_queue_reorder_preserves_playing_item():
    queue=Queue([song('a'),song('b'),song('c')],1)
    queue.move(0,2)
    assert queue.current['id']=='b'
    assert queue.index==0
    queue.remove(2)
    assert queue.current['id']=='b'


def test_queue_repeat_and_next():
    queue=Queue([song('a'),song('b')],1)
    assert queue.candidate() is None
    assert queue.candidate('all')==0
    assert queue.candidate('one')==1
    assert queue.candidate('one',manual=True) is None
    queue.add([song('c')],next=True)
    assert queue.candidate()==2


def test_shuffle_does_not_pick_current():
    queue=Queue([song('a'),song('b')],0)
    assert all(queue.candidate(shuffle=True)==1 for _ in range(20))


def test_normalization():
    item=song('track')
    assert item['duration']==225
    assert item['artist']=='Artist'
    assert item['kind']=='songs'


def test_private_atomic_settings_and_export(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'ROOT',tmp_path)
    settings=dict(config.DEFAULTS,oauth_client_secret='secret',volume=83)
    config.save(settings)
    assert config.load()['volume']==83
    assert (tmp_path/'settings.json').stat().st_mode & 0o777==0o600
    config.export(tmp_path/'backup.json',settings)
    assert 'secret' not in (tmp_path/'backup.json').read_text()
    with pytest.raises(ValueError): config.export(tmp_path/'backup.json',settings)


@pytest.mark.parametrize('changes',[{'account':'../escape'},{'volume':101},{'offset':float('nan')},
    {'key_next':' '},{'visualizer':'yes'},{'viz_source':'bad\nvalue'}])
def test_invalid_settings(changes):
    with pytest.raises(ValueError): config.validate(dict(config.DEFAULTS,**changes))


def test_queue_import_rejects_malformed():
    assert validate_queue([song('a')])[0]['id']=='a'
    with pytest.raises(ValueError): validate_queue([{'url':'https://example.com'}])
    with pytest.raises(ValueError): validate_queue([dict(song('a'),duration=float('inf'))])


def test_local_lyrics_are_independent(tmp_path):
    audio=tmp_path/'song.wav'
    audio.touch()
    audio.with_suffix('.lrc').write_text('[00:01.00]one\n[00:03.00]two')
    service=Service(dict(config.DEFAULTS))
    doc=service.get_lyrics(dict(song('a'),path=str(audio)))
    assert doc.index(2)==0
    assert doc.lines[1].text=='two'


def test_api_filters_explicit():
    service=Service(dict(config.DEFAULTS,hide_explicit=True))
    assert not service.items([{'title':'x','isExplicit':True}])


def test_album_expansion_adds_album_metadata():
    service=Service(dict(config.DEFAULTS))
    service.call=Mock(return_value={'title':'Album','tracks':[{'videoId':'song','title':'Song'}]})
    item=track({'title':'Album','resultType':'albums','browseId':'MPREabc','thumbnails':[{'url':'https://example.com/art'}]})
    result=service.expand(item)
    assert result[0]['album']=='Album'
    assert result[0]['art']=='https://example.com/art'


def test_mpris_metadata_uses_tmusic_identity():
    from tmusic.mpris import Media,Root
    player=Mock()
    player.playing_item=song('a')
    player.duration=225
    player.position=12.5
    media=Media(player)
    assert Root().Identity=='tmusic'
    assert media.Position==12_500_000
    assert media.Metadata['xesam:title'].value=='a'
    assert media.Metadata['mpris:length'].value==225_000_000


def test_discord_privacy_controls_and_disable():
    from tmusic.integrations import Discord
    settings=dict(config.DEFAULTS,discord=True,discord_client_id='12345',discord_artist=False,
                  discord_album=False,discord_artwork=False,discord_time=False,discord_link=False)
    discord=Discord(settings)
    client=Mock()
    discord.clients={"test":client}
    discord.last_scan=__import__("time").monotonic()
    discord.client_id='12345'
    discord.update(dict(track=song('a'),status='Playing',position=10,duration=225,speed=1))
    assert client.update.call_args.args==({'type':2,'name':'tmusic','details':'a'},)
    settings['discord']=False
    discord.update(dict(track=song('a'),status='Playing'))
    assert client.update.call_args.args==(None,)
    client.close.assert_called_once()


def test_discord_does_not_connect_when_disabled():
    from tmusic.integrations import Discord
    discord=Discord(dict(config.DEFAULTS))
    discord.update({})
    assert not discord.clients


def test_speed_set_by_mpris_can_be_saved():
    assert config.validate(dict(config.DEFAULTS,speed=1.1))['speed']==1.1


def test_watch_playlist_metadata():
    item=track({'videoId':'x','title':'Song','length':'4:02','thumbnail':[{'url':'https://example.com/a'}]})
    assert item['duration']==242
    assert item['art']=='https://example.com/a'


def test_resolver_checks_audio_before_accepting(monkeypatch):
    import requests
    import yt_dlp
    from unittest.mock import MagicMock
    service=Service(dict(config.DEFAULTS,account='test_guest'))
    monkeypatch.setattr(service.__class__,'account_path',property(lambda _:Path('/nonexistent/tmusic-test')))
    extractor=MagicMock()
    extractor.__enter__.return_value.extract_info.return_value={'url':'https://example.com/audio','http_headers':{}}
    factory=Mock(return_value=extractor)
    monkeypatch.setattr(yt_dlp,'YoutubeDL',factory)
    denied=MagicMock()
    denied.__enter__.return_value.raise_for_status.side_effect=requests.HTTPError('403')
    accepted=MagicMock()
    get=Mock(side_effect=[denied,accepted])
    monkeypatch.setattr(requests,'get',get)
    assert service.resolve(song('a'))['url']=='https://example.com/audio'
    assert get.call_count==2
    assert factory.call_args_list[0].args[0]['extractor_args']['youtube']['player_client']==['visionos']
    assert get.call_args.kwargs['headers']['Range']=='bytes=0-'
