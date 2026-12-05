"""Run with dbus-run-session -- .venv/bin/python tests/integration_local.py."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import wave

from tmusic import config,diagnostics
from tmusic.runtime import Runtime,request
from tmusic.service import track
from dbus_next.aio import MessageBus


def wait_for(test,timeout=8):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if test(): return
        time.sleep(.05)
    raise AssertionError('Timed out')

async def check_mpris():
    bus=await MessageBus().connect()
    try:
        introspection=await bus.introspect('org.mpris.MediaPlayer2.tmusic','/org/mpris/MediaPlayer2')
        obj=bus.get_proxy_object('org.mpris.MediaPlayer2.tmusic','/org/mpris/MediaPlayer2',introspection)
        props=obj.get_interface('org.freedesktop.DBus.Properties')
        state=await props.call_get_all('org.mpris.MediaPlayer2.Player')
        assert state['Metadata'].value['xesam:title'].value=='First'
        assert state['PlaybackStatus'].value=='Playing'
        media=obj.get_interface('org.mpris.MediaPlayer2.Player')
        await media.call_pause()
        await asyncio.sleep(.2)
        assert (await props.call_get('org.mpris.MediaPlayer2.Player','PlaybackStatus')).value=='Paused'
        await media.call_play()
    finally: bus.disconnect()


with tempfile.TemporaryDirectory(prefix='tmusic-test-') as temp:
    root=Path(temp)
    config.ROOT=root/'config'
    config.STATE=root/'state'
    config.CACHE=root/'cache'
    import tmusic.runtime as runtime_module
    (root/'runtime').mkdir(mode=0o700)
    runtime_module.runtime_dir=lambda:root/'runtime'
    import tmusic.control as control_module
    control_module.runtime_dir=runtime_module.runtime_dir
    songs=[]
    for name in ('First','Second'):
        path=root/(name+'.wav')
        with wave.open(str(path),'wb') as file:
            file.setnchannels(2)
            file.setsampwidth(2)
            file.setframerate(48000)
            file.writeframes(b'\x00'*48000*4*5)
        item=track({'videoId':name,'title':name,'duration_seconds':5,'artists':[{'name':'Integration test'}]})
        item['path']=str(path)
        songs.append(item)
    settings=dict(config.DEFAULTS,volume=0,lyrics=False,restore_queue=False,remember_history=False)
    diagnostics.configure(settings)
    runtime=Runtime(settings)
    try:
        runtime.player.play_items(songs)
        wait_for(lambda:request('status')['position']>.3)
        wait_for(lambda:runtime.integrations.mpris is not None)
        asyncio.run(check_mpris())
        print('MPRIS metadata and controls passed',flush=True)
        bar=request('bar')
        assert bar['title']=='First' and bar['alt']=='playing' and bar['display']=='icon'
        request('bar-action',action='pause')
        wait_for(lambda:request('bar')['alt']=='paused')
        request('bar-action',action='play')
        wait_for(lambda:request('bar')['alt']=='playing')
        print('Bar metadata and menu playback actions passed',flush=True)
        previous_media=runtime.integrations.mpris
        runtime.integrations.refresh_media()
        assert runtime.integrations.mpris is not previous_media
        asyncio.run(check_mpris())
        print('Desktop player rediscovery passed',flush=True)
        tlyrics=Path(__file__).resolve().parents[2]/'tlyrics'/'tlyrics.py'
        if tlyrics.exists():
            output=subprocess.check_output(['python3',str(tlyrics),'--status','--player','tmusic'],text=True)
            assert json.loads(output)['title']=='First'
            print('tlyrics detected tmusic and read the playing track',flush=True)
        request('seek',value=1,absolute=True)
        wait_for(lambda:1<=request('status')['position']<2)
        wait_for(lambda:request('status')['track']['title']=='Second',timeout=9)
        assert runtime.player.queue.index==1
        print('Gapless queue handoff passed',flush=True)
        request('previous')
        wait_for(lambda:request('status')['track']['title']=='First')
        runtime.player.settings['crossfade']=1
        runtime.player.invalidate()
        wait_for(lambda:request('status')['track']['title']=='Second',timeout=9)
        wait_for(lambda:runtime.player.fading is None)
        print('Crossfade handoff passed',flush=True)
        request('stop')
        assert request('status')['status']=='Stopped'
    except Exception:
        print(runtime.player.status(),flush=True)
        print(runtime.player.engine.props,flush=True)
        print((config.STATE/'diagnostics.log').read_text(),flush=True)
        raise
    finally: runtime.close()
    print('Local playback and private IPC passed',flush=True)
