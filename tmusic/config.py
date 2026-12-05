"""Settings, private storage and backups."""
import copy
import json
import math
import os
from pathlib import Path
import tempfile

ROOT = Path(os.environ.get('XDG_CONFIG_HOME', Path.home()/'.config'))/'tmusic'
STATE = Path(os.environ.get('XDG_STATE_HOME', Path.home()/'.local/state'))/'tmusic'
CACHE = Path(os.environ.get('XDG_CACHE_HOME', Path.home()/'.cache'))/'tmusic'
APPEARANCE = json.loads(Path(__file__).with_name('appearance.json').read_text())
DEFAULTS = APPEARANCE['defaults'] | dict(
    volume=70, speed=1.0, shuffle=False, repeat='off', autoplay=False, viz_source='auto',
    quality='best', normalize=False, audio_device='auto', crossfade=0,
    bass=0, mid=0, treble=0, seek_step=10, start_paused=False,
    restore_queue=True, restore_position=True, remember_history=True, history_limit=500,
    search_filter='songs', search_limit=40, language='en', country='GB',
    hide_explicit=False, mouse=True, confirm_quit=False,
    lyrics=True, lyrics_source='auto', local_folder=str(Path.home()/'Music'),
    notifications=False, mpris=True, discord=False, discord_client_id='1576021203108495370',
    discord_idle=True, discord_idle_name='tmusic', discord_idle_details='Browsing music', discord_idle_state='Choosing what to play',
    discord_idle_context=True, discord_idle_search='Searching for music', discord_idle_offline='Browsing offline music', discord_idle_cinema='Choosing music in Cinema',
    discord_button1_label='', discord_button1_url='', discord_button2_label='', discord_button2_url='', discord_buttons_idle=False,
    check_updates=True, discord_name='tmusic', discord_details='{title}', discord_state='{artist}',
    dock_browse={}, dock_cinema={}, layout_profiles={}, app_layout='library', inline_lyrics=True, cinema_lyrics=False, cinema_visualizer=False, download_folder=str(Path.home()/'Music'/'tmusic'),
    offline=False, download_lyrics=True,
    discord_artist=True, discord_album=True, discord_artwork=True, discord_time=True,
    discord_link=True, discord_paused=False, listenbrainz=False, lastfm=False,
    external_scrobbler='none', scrobbler_autostart=True,
    lastfm_api_key='', lastfm_api_secret='', browser='auto', browser_profile='',
    session_reconnect=True, menu_border='rounded', menu_highlight='accent', menu_marker='bar', menu_width='balanced', menu_counts=True,
    account='default', oauth_client_id='', oauth_client_secret='',
    network_timeout=15, retries=2, cache_mb=128, sleep_minutes=0,
    key_play_pause=' ', key_next='n', key_previous='p', key_search='/',
    key_enqueue='a', key_play_next='N', key_restart='r', key_settings='s', key_queue='e', key_lyrics='l', key_visualizer='v', key_actions='o',
)
from .desktop import DEFAULTS as DESKTOP_DEFAULTS, BAR_ACTIONS
DEFAULTS.update(DESKTOP_DEFAULTS)
from .keybindings import ACTIONS
DEFAULTS.update({'key_'+action:spec[0] for action,spec in ACTIONS.items()})
DEFAULTS.update(keyboard_layout='qwerty',keyboard_rows='1234567890|qwertyuiop|asdfghjkl|zxcvbnm',close_behavior='background')
CHOICES = APPEARANCE['choices'] | dict(
    volume=[0,10,20,30,40,50,60,70,80,90,100], speed=[0.5,0.75,1.0,1.25,1.5,2.0],
    external_scrobbler=['none','pano','rescrobbled'],
    bar_display=['icon','text','both','hover'],
    bar_max_length=[16,24,32,48,64,96,128],bar_bands=[4,8,12,16,24],
    tray_left=[value for value in BAR_ACTIONS if value!='menu'],
    tray_middle=[value for value in BAR_ACTIONS if value!='menu'],
    keyboard_layout=['qwerty','spanish','azerty','qwertz','custom'], close_behavior=['background','quit'],
    repeat=['off','all','one'], quality=['best','balanced','low'],
    crossfade=[0,1,2,3,5,8], bass=[-12,-6,-3,0,3,6,12], mid=[-12,-6,-3,0,3,6,12],
    treble=[-12,-6,-3,0,3,6,12], seek_step=[5,10,15,30,60],
    history_limit=[100,500,1000,5000], search_filter=['songs','videos','albums','artists','playlists'],
    search_limit=[20,40,80,100], lyrics_source=['auto','lrclib','youtube'],
    browser=['auto','firefox','chrome','chromium','brave','edge','vivaldi','opera'],
    app_layout=['library','cinema'],
    network_timeout=[5,10,15,30,60], retries=[0,1,2,3], cache_mb=[32,64,128,256,512],
    menu_border=['rounded','line','double','none'], menu_highlight=['accent','reverse','bold'],
    menu_marker=['bar','chevron','dot','none'], menu_width=['compact','balanced','wide'],
    sleep_minutes=[0,15,30,45,60,90,120],
)
for action in ('left','right','middle','scroll_up','scroll_down'):
    CHOICES['bar_'+action]=BAR_ACTIONS if action=='right' else [value for value in BAR_ACTIONS if value!='menu']

for obsolete in ('viz_backend','viz_source'):
    DEFAULTS.pop(obsolete,None)
    CHOICES.pop(obsolete,None)

for key, value in DEFAULTS.items():
    if isinstance(value, bool):
        CHOICES[key] = [False, True]

CATEGORIES = {
    'Playback': ['volume','speed','shuffle','repeat','autoplay','quality','seek_step','start_paused','crossfade','sleep_minutes'],
    'Sound': ['normalize','audio_device','bass','mid','treble'],
    'Appearance': ['app_layout','layout_profiles','dock_browse','dock_cinema','inline_lyrics','cinema_lyrics','cinema_visualizer','theme','background','border','title_style','show_header','show_status','show_hints','progress','progress_style','fps'],
    'Menus': ['menu_border','menu_highlight','menu_marker','menu_width','menu_counts'],
    'Lyrics': ['lyrics','lyrics_source','layout','align','word_sync','word_style','spacing','timestamps','offset','center_active','max_width','dim_inactive','active_marker'],
    'Lyric colours': ['gradient','palette','glow','pulse','animate_gradient','underline_word'],
    'Visualizer': ['visualizer','viz_layout','viz_position','viz_height','viz_width','viz_bars','viz_channels','viz_fps'],
    'Visualizer response': ['viz_sensitivity','viz_autosens','viz_noise','viz_smoothing','viz_decay','viz_peaks'],
    'Visualizer colours': ['viz_colour','viz_palette','viz_gradient','viz_glyph','viz_gap'],
    'Search & discovery': ['search_filter','search_limit','hide_explicit','language','country'],
    'Account': ['account','browser','browser_profile','session_reconnect','oauth_client_id','oauth_client_secret'],
    'Discord activity': ['discord','discord_name','discord_details','discord_state','discord_artist','discord_album','discord_artwork','discord_time','discord_link','discord_paused'],
    'Discord buttons': ['discord_button1_label','discord_button1_url','discord_button2_label','discord_button2_url','discord_buttons_idle','discord_link'],
    'Discord idle': ['discord_idle','discord_idle_context','discord_idle_search','discord_idle_offline','discord_idle_cinema','discord_idle_name','discord_idle_details','discord_idle_state'],
    'Downloads': ['download_folder','offline','download_lyrics'],
    'Desktop & scrobbling': ['mpris','notifications','external_scrobbler','scrobbler_autostart','listenbrainz','lastfm','lastfm_api_key','lastfm_api_secret'],
    'Library & session': ['local_folder','restore_queue','restore_position','remember_history','history_limit'],
    'Updates': ['check_updates'],
    'Controls': ['key_enqueue','key_play_next','key_restart','mouse','confirm_quit','key_play_pause','key_next','key_previous','key_search','key_settings','key_queue','key_lyrics','key_visualizer','key_actions'],
    'Advanced integrations': ['discord_client_id'],
    'Network & privacy': ['network_timeout','retries','cache','cache_mb','show_diagnostics','log_level','log_files'],
}
SECRETS = {'oauth_client_secret','lastfm_api_secret'}

def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(prefix='.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def read_json(path, fallback):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return copy.deepcopy(fallback)

def validate(values):
    values=dict(values)
    if values.get('app_layout') in ('split','compact'):
        if values['app_layout']=='split': values['inline_lyrics']=True
        values['app_layout']='library'
    result = copy.deepcopy(DEFAULTS)
    for key, value in values.items():
        if key=='layout_profiles':
            from .layout_profiles import validate as validate_profiles
            result[key]=validate_profiles(value)
            continue
        if key not in DEFAULTS:
            continue
        if key in ('dock_browse','dock_cinema'):
            from .docking import validate as validate_layout
            result[key]=validate_layout(value)
            continue
        default = DEFAULTS[key]
        if type(value) is not type(default) and not (type(default) is float and type(value) is int):
            raise ValueError(f'Invalid value for {key.replace("_", " ")}')
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f'Invalid value for {key}')
        if key in CHOICES and key not in {'volume','speed'} and value not in CHOICES[key]:
            raise ValueError(f'Unsupported value for {key.replace("_", " ")}')
        if key == 'volume' and not 0 <= value <= 100:
            raise ValueError('Volume must be between 0 and 100')
        if key == 'speed' and not .5 <= value <= 2:
            raise ValueError('Speed must be between 0.5 and 2')
        if isinstance(value, str) and (len(value) > 4096 or any(ord(c)<32 for c in value)):
            raise ValueError(f'Invalid text for {key}')
        if key in ('discord_button1_url','discord_button2_url') and value:
            from .discord_activity import button_url, PLACEHOLDERS
            sample={name:'example' for name in PLACEHOLDERS};sample['track_url']='https://music.youtube.com/watch?v=example'
            if not button_url(value,sample): raise ValueError('Button URLs must be HTTP(S) links or {track_url}; use supported placeholders')
        result[key] = value
    from .keybindings import validate as validate_keys
    validate_keys(result)
    if not result['account'] or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in result['account']):
        raise ValueError('Account names use letters, numbers, underscores and hyphens')
    if result['external_scrobbler'] != 'none' or result['tray_enabled']: result['mpris'] = True
    return result

def migrate_shortcuts(values):
    values=dict(values)
    # Keep custom shortcuts; migrate the previous default playback keys.
    for key,old,new in ([] if 'key_background' in values else [('key_actions','a','o'),('key_next','>','n'),('key_previous','<','p')]):
        if values.get(key)==old and new not in [v for k,v in values.items() if k.startswith('key_') and k!=key]:
            values[key]=new
    from .keybindings import decode
    used={decode(v) for k,v in values.items() if k.startswith('key_') and k in DEFAULTS and v}
    for key,default in DEFAULTS.items():
        if key.startswith('key_') and key not in values:
            values[key]=default if decode(default) not in used else ''
            if values[key]: used.add(decode(values[key]))
    return values

def load():
    values=read_json(ROOT/'settings.json', {})
    if 'bar_display' not in values and values.get('bar_right')=='show': values['bar_right']='menu'
    values=migrate_shortcuts(values)
    if not values.get('discord_client_id'): values['discord_client_id']=DEFAULTS['discord_client_id']
    return validate(values)

def save(settings):
    write_json(ROOT/'settings.json', validate(settings))

def export(path, settings):
    path = Path(path).expanduser()
    if path.exists():
        raise ValueError('Choose a new file for the backup')
    write_json(path, {k:v for k,v in settings.items() if k not in SECRETS})

def import_settings(path):
    with Path(path).expanduser().open() as handle:
        return validate(migrate_shortcuts(json.load(handle)))
