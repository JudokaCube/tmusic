"""One navigation tree for settings, setup actions and global search."""
from dataclasses import dataclass, field
from . import config

# Kept in stored settings for old backups, but unused by the unified renderer.
RETIRED_KEYS={'title_style','show_header','show_status','progress'}

LABELS = {
    'bar_display':'Show on bar','bar_icon':'Noctalia icon','bar_symbol':'Waybar icon',
    'bar_left':'Left click','bar_right':'Right click','bar_middle':'Middle click',
    'bar_scroll_up':'Scroll up','bar_scroll_down':'Scroll down',
'lastfm':'Last.fm (built-in)','listenbrainz':'ListenBrainz (built-in)',
          'scrobbler_autostart':'Start scrobbler with tmusic','external_scrobbler':'Selected scrobbler','audio_device':'Output device','app_layout':'Browse or Cinema','layout':'Lyric scrolling style',
          'account':'Current account','offset':'Lyric timing offset','fps':'Screen refresh rate',
          'layout_profiles':'Saved layout profiles','discord_link':'Default YouTube button',
          'key_enqueue':'Add to queue shortcut','key_play_next':'Play next shortcut'}

SEARCH_ALIASES = {
    '@pano':'free lastfm last.fm scrobbling install no api key',
    '@rescrobbled':'free listenbrainz scrobbling install daemon',
    '@external_scrobbler':'scrobbling select connection built-in external stop',
    '@signin':'login log in youtube google sign in',
    '@import_browser':'login cookies firefox chrome chromium existing session',
    '@audio':'speakers headphones headset output sound device',
    '@layouts':'arrange resize move panels reset layout profiles cinema',
    '@backup':'backup restore export import reset defaults',
    'volume':'loud louder quiet quieter sound level',
    'theme':'color colour colors colours accent',
    'background':'color colour colors colours',
    'word_sync':'karaoke words highlighting synchronization',
    'offset':'lyrics early late delay synchronization',
    'normalize':'equal loudness volume leveling levelling',
    'offline':'internet connection offline listening',
}

@dataclass
class Page:
    title: str
    description: str
    keys: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    pages: list = field(default_factory=list)

# IDs are shared by category browsing and search, so both open the same tools.
ACTIONS = {
    'noctalia':('Install Noctalia widget','Add the tmusic bar widget to Noctalia 5. Customize text and controls below.'),
    'waybar':('Export Waybar module','Save a ready-to-use Waybar module. Add custom/tmusic to your bar.'),
    'keyboard':('Keyboard and shortcuts','Preview your keyboard, find assigned keys and change any shortcut.'),
    'audio':('Choose audio output','Select speakers, headphones or another available output device.'),
    'layouts':('Layouts and saved profiles','Arrange Browse and Cinema, save or load profiles, or restore the default layout.'),
    'presets':('Apply a visual preset','Choose a built-in look for lyrics or the visualizer.'),
    'signin':('Sign in with Google','Open your browser and connect YouTube Music.'),
    'import_browser':('Connect signed-in browser','Import your existing browser session.'),
    'switch_account':('Switch Google account','Choose a saved account or create a separate account slot.'),
    'disconnect':('Disconnect Google account','Remove the active app login; your browser stays signed in.'),
    'oauth':('Connect with Google OAuth','Advanced alternative requiring your own Google client credentials.'),
    'lastfm':('Connect Last.fm with your own API key','Enter your key and secret, then approve in your browser. Existing keys scrobble free; new keys require Last.fm Pro.'),
    'pano_repair':('Connect tmusic to Pano','Enable tmusic in Pano and refresh desktop playback discovery. Sign into Pano first.'),
    'pano':('Set up Pano Scrobbler','Free Last.fm or ListenBrainz without your own Last.fm key. Installs the desktop app and opens sign-in.'),
    'rescrobbled':('Set up Rescrobbled','Automatically install a lightweight background scrobbler. Free ListenBrainz; Last.fm needs your own API key.'),
    'external_scrobbler':('Manage selected scrobbler','Reopen the selected app, check launch status, or return to built-in connections.'),
    'lastfm_finish':('Finish Last.fm connection','Complete the connection after approving it in your browser.'),
    'listenbrainz':('Connect ListenBrainz','Save your ListenBrainz user token in the system keyring.'),
    'scrobble_status':('Check scrobbling status','See whether Last.fm and ListenBrainz are sending your plays.'),
    'discord':('Check Discord connection','Enable sharing, inspect the connection or send a test.'),
    'updates':('Check or install updates','Check the tmusic GitHub repository and install an available update.'),
    'backup':('Back up or restore settings','Export settings, import a backup, or reset all settings.'),
}


def pages():
    cat=config.CATEGORIES
    google=Page('Google account','Sign-in, saved accounts and browser preferences.',
        keys=['browser','browser_profile','session_reconnect'],
        actions=['signin','import_browser','switch_account','disconnect'],
        pages=[Page('Advanced Google login','Only needed for the separate OAuth login method.',
                    keys=['oauth_client_id','oauth_client_secret'],actions=['oauth'])])
    discord=Page('Discord','Sharing, custom text, buttons and idle activity.',actions=['discord'],pages=[
        Page('Activity text and privacy','Choose what Discord shows while music is playing.',keys=[k for k in cat['Discord activity'] if k!='discord_link']),
        Page('Buttons','Public links shown on your Discord profile.',keys=cat['Discord buttons']),
        Page('Idle text','What Discord shows while searching or when nothing is playing.',keys=cat['Discord idle']),
        Page('Advanced Discord setup','Use a different public Discord application ID.',keys=['discord_client_id'])])
    result=[
        Page('Playback & sound','Volume, playback behaviour, equalizer and audio output.',actions=['audio'],pages=[
            Page('Playback','Queue behaviour, quality, speed and sleep timer.',keys=cat['Playback']),
            Page('Sound','Volume normalization and equalizer.',keys=[k for k in cat['Sound'] if k!='audio_device'])]),
        Page('Layout & appearance','Panels, saved layouts, colours and menu appearance.',actions=['layouts','presets'],pages=[
            Page('Screen appearance','Theme, borders, progress style and shortcut hints.',keys=[k for k in cat['Appearance'] if k not in RETIRED_KEYS and k not in ('app_layout','layout_profiles','dock_browse','dock_cinema','inline_lyrics','cinema_lyrics','cinema_visualizer')]),
            Page('Visible panels','Show lyrics and the visualizer in Browse or Cinema.',keys=['inline_lyrics','cinema_lyrics','cinema_visualizer']),
            Page('Menus','Selection style, borders, width and item counts.',keys=cat['Menus'])]),
        Page('Lyrics','Sources, synchronization, scrolling and word highlighting.',pages=[
            Page('Lyrics and timing','Choose lyric sources and adjust synchronization.',keys=['lyrics','lyrics_source','word_sync','offset']),
            Page('Text and scrolling','Alignment, spacing, timestamps and active-line style.',keys=[k for k in cat['Lyrics'] if k not in ('lyrics','lyrics_source','word_sync','offset')]),
            Page('Colours and effects','Lyric palettes, glow and animation.',keys=cat['Lyric colours'])]),
        Page('Visualizer','Enable the spectrum and adjust its appearance and response.',pages=[
            Page('Display','Style, size and refresh rate.',keys=[k for k in cat['Visualizer'] if k not in ('viz_position','viz_height')]),
            Page('Audio response','Sensitivity, smoothing and peak behaviour.',keys=cat['Visualizer response']),
            Page('Colours','Palette, glyphs and gradients.',keys=cat['Visualizer colours'])]),
        Page('Library & downloads','Offline listening, local files, search and saved sessions.',pages=[
            Page('Downloads and offline mode','Download folder, saved lyrics and offline listening.',keys=cat['Downloads']),
            Page('Library and session','Local music, queue restoration and listening history.',keys=cat['Library & session']),
            Page('Search and discovery','Result types, language, region and explicit content.',keys=cat['Search & discovery'])]),
        Page('Accounts & integrations','Google sign-in, Discord, Last.fm and desktop controls.',pages=[google,discord,
            Page('Listening history services','Choose where to save your listening history.',
                 actions=['external_scrobbler','scrobble_status'], keys=['scrobbler_autostart'], pages=[
                     Page('External scrobblers','Install an app or repair its connection.',actions=['pano','pano_repair','rescrobbled']),
                     Page('Last.fm','Use your own API key and connect your account.',actions=['lastfm','lastfm_finish'],keys=['lastfm','lastfm_api_key','lastfm_api_secret']),
                     Page('ListenBrainz','Connect a free ListenBrainz account.',actions=['listenbrainz'],keys=['listenbrainz'])]),
            Page('Desktop controls','Media keys and desktop notifications.',keys=['mpris','notifications'])]),
        Page('Desktop bars','A normal tray icon while tmusic runs. Optional song widgets and spectrum.',actions=['noctalia','waybar'],pages=[
            Page('Tray icon','Appears while tmusic is running, including in the background. Right click opens the desktop’s normal app menu. Scroll actions follow Bar controls.',keys=['tray_enabled','tray_icon','tray_left','tray_middle','tray_tooltip']),
            Page('Widget appearance','Icon by default. Choose text, both, or text on hover (Noctalia). Icon is a Noctalia glyph name; symbol is used by Waybar.',keys=['bar_enabled','bar_display','bar_icon','bar_symbol','bar_color','bar_hide_idle']),
            Page('Song text','Use {title}, {artist}, {album}, {status}, {elapsed}, {duration}, {queue_length}, {volume}, {icon} and {spectrum}.',keys=['bar_format','bar_idle','bar_tooltip','bar_max_length','bar_play_icon','bar_pause_icon','bar_stop_icon']),
            Page('Bar controls','Right click opens the player menu by default. Choose click and scroll actions. Terminal command includes its launch flag, for example kitty -e.',keys=['bar_left','bar_right','bar_middle','bar_scroll_up','bar_scroll_down','terminal_command']),
            Page('Bar visualizer','Optional spectrum for custom song widgets.',keys=['bar_visualizer','bar_bands','bar_glyphs'])]),
        Page('Keyboard & mouse' ,'Keyboard preview, shortcuts and closing behaviour.',actions=['keyboard'],
             keys=['keyboard_layout','keyboard_rows','mouse','confirm_quit','close_behavior']),
        Page('Privacy & troubleshooting','Network timeouts, cache and diagnostic logging.',keys=cat['Network & privacy']),
        Page('Updates & backups','App updates, settings backups and reset.',actions=['updates','backup'],keys=['check_updates']),
    ]
    return result

# Settings that launch an existing tool instead of showing an editable text field.
TOOL_KEYS={**{k:'keyboard' for k in config.DEFAULTS if k.startswith('key_')},'external_scrobbler':'external_scrobbler','viz_position':'layouts','viz_height':'layouts','account':'switch_account','audio_device':'audio','app_layout':'layouts','layout_profiles':'layouts','dock_browse':'layouts','dock_cinema':'layouts'}


def entries():
    """Return every setting/action once, with its location for search results."""
    result=[]
    def walk(page,path):
        path=path+[page.title]
        for action in page.actions: result.append(('@'+action,' / '.join(path),ACTIONS[action][1]))
        for key in page.keys: result.append((key,' / '.join(path),page.description))
        for child in page.pages: walk(child,path)
    for page in pages(): walk(page,[])
    return result


def find(title):
    def walk(page):
        if page.title==title: return page
        for child in page.pages:
            found=walk(child)
            if found: return found
    for page in pages():
        found=walk(page)
        if found: return found
    raise ValueError('Unknown settings page: '+title)
