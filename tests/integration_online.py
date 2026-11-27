"""Optional public search, stream and muted decoding smoke test; no account access."""
import time
from tmusic.config import DEFAULTS
from tmusic.service import Service
from tmusic.player import MPV

settings=dict(DEFAULTS,volume=0,account='integration_guest',network_timeout=10)
service=Service(settings)
items=service.search('Chopin nocturne op 9 no 2')
assert items
print('Public search passed',flush=True)
stream=service.resolve(items[0])
assert stream['url'].startswith('https://')
player=MPV(settings)
try:
    player.command('request_log_messages','warn')
    player.load(stream)
    player.command('set_property','pause',False)
    until=time.monotonic()+20
    while time.monotonic()<until:
        if (player.props.get('time-pos') or 0)>.5: break
        time.sleep(.1)
    if not (player.props.get('time-pos') or 0)>.5:
        import re
        while not player.events.empty():
            event=player.events.get()
            if event.get('event')=='log-message':
                print(re.sub(r'https?://\S+','[stream URL]',event.get('text','')),flush=True)
    assert (player.props.get('time-pos') or 0)>.5, 'Resolved stream did not decode'
    print('Direct stream resolved and decoded in mpv (muted)',flush=True)
finally: player.close()
