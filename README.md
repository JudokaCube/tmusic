# tmusic

<img src="logo.png" width="120" alt="tmusic logo">

**YouTube Music in your terminal.** A Linux music player with ad-free audio playback, browser sign-in, offline downloads, lyrics and optional Discord activity.

## Installation

Requires **Python 3.11+**, **mpv 0.38+**, and **Node.js or Deno**. For the visualizer, install `parec` and `pactl` (`libpulse` on Arch, `pulseaudio-utils` on Debian/Ubuntu). PulseAudio and PipeWire-Pulse are supported.

```sh
git clone https://github.com/JudokaCube/tmusic.git
cd tmusic
sh install.sh
tmusic
```

The installer adds **tmusic** to your app menu, Rofi (`drun`) and other desktop launchers. It opens in your configured terminal. Existing installations can add or repair the entry with `tmusic install-desktop`.

Ensure `~/.local/bin` is on your `PATH`. Press **F8 → Check GitHub now → Install available update** to update in the app, then fully quit with **Shift+Q** and reopen tmusic. Automatic GitHub checks run at most once per day; turn them off under **Settings → Updates & backups**. Offline mode disables checks. In-app updates use the installer’s virtual environment and leave your source checkout and settings alone. You can also update a source checkout with `git pull` and `sh install.sh`.

## Getting started

1. Press `/` or **F3** to find music. Select a result and press **Enter** to play a song or open a collection.
2. Press `i` or click **Sign in** to connect your browser session and load your playlists. Keep a normal browser window open and sign in at YouTube Music.
3. Press **2** for Cinema: song details, progress and an optional visualizer. Press **1** to return to Browse. Press **l** to show or hide lyrics directly in Browse or Cinema, and **v** to toggle the visualizer. Each view remembers its own panel choices. **3** opens full-screen lyrics. Searching in Cinema opens a results picker where you can play a song, queue it, or put it next without leaving Cinema. Browse and Cinema use the same customizable layout system. **F6** manages layout profiles and restores defaults.
4. Open **Menu** for playback options, downloads and other features. Shortcuts are optional.
5. Open **Settings** with `s` for a control dashboard. Start with **Quick controls**, or press **Tab** to browse categories and the visible section list. Click a section or use **F2/F3** to switch sections without opening another menu. Use **Left/Right** to adjust choices and **Enter** to toggle switches or open an editor. Type to search every setting and setup tool instantly; **Esc** clears the search or returns to music. Changes save immediately. **Changed from defaults** shows your customized preferences.

Browser and profile selection are under **Settings → Accounts & integrations → Google account**. Rejected browser sessions are renewed automatically when the same account is still signed in; you can turn this off with **Session reconnect**. Connection failures do not remove saved accounts. Google OAuth is a separate, advanced option requiring your own [Google OAuth credentials](https://ytmusicapi.readthedocs.io/en/stable/setup/oauth.html). Its sign-in screen displays the approval code and waits for browser authorization; Esc cancels.

## Features

| Area | Features |
| --- | --- |
| Music | Search songs, albums, artists, videos and playlists; charts, recommendations and your account library |
| Playback | Queue editing, shuffle, repeat, radio, autoplay, gapless playback, optional crossfade and sleep timer |
| Sound | Quality selection, volume, playback speed, EQ, normalization and audio outputs |
| Library | Playlist editing, likes, artist follows, local music, history and saved sessions |
| Downloads | Save a song, selected songs or a full playlist/album, with available lyrics; offline mode |
| Lyrics | Synced and local lyrics, word highlighting, timing adjustment and browser translation |
| Appearance | Themes, customizable Browse/Cinema panels, saved layout profiles and an audio visualizer |
| Integrations | Discord activity, media keys, MPRIS, notifications, Last.fm and ListenBrainz |
| Settings | Search, categories, presets, configurable shortcuts and backup/restore |

The visualizer captures only tmusic’s audio, never the desktop mix. Playback prefers PulseAudio/PipeWire-Pulse so its stream can be isolated. Explicit native PipeWire or ALSA output devices can play audio but may leave the visualizer unavailable.

Lyrics and the visualizer are built in. **tlyrics is optional and independent**; it can follow tmusic through MPRIS.

## Controls

Use **Menu**, **Layouts** and **Options** to explore features with the mouse. The library sidebar gives direct access to Cinema, Queue, Downloads and Settings. The footer shows shortcuts for the focused panel; Tab cycles through interactive panels; Shift+Tab goes back. Playback controls, repeat, shuffle and radio live in the player strip. **F1 Help** has short guides for common tasks. The existing letter shortcuts also work. Menus support typing to filter, arrows to choose, **Enter** to select and **Esc** to go back.

In the keyboard editor, type to find an action, press **Enter**, then press its new shortcut. Conflicts name the action already using that key. **F6** accepts a typed key name or a blank value to unbind; **F4** restores defaults. Larger terminals show a centered keyboard map with the selected shortcut highlighted.

| Key | Action |
| --- | --- |
| `1` / `2` / `3` | Browse / Cinema / lyrics |
| `4` / `5` / `6` | Queue / downloads / settings |
| F4 / F5 / F6 / F7 | Song options / main menu / layout profiles / arrange panels |
| `/` / Enter | Search / play or open selection |
| Space / `+` / `-` | Pause / volume up / volume down |
| ← / → | Seek backward / forward |
| `n` / `p` / `r` | Next / previous / restart song (`>` and `<` also work) |
| `a` / Shift+N | Add selection to queue / play selection next |
| F8 | Check GitHub and install updates |
| Tab / Ctrl+K | Next interactive panel / all pages |
| `e` / `l` / `v` / `c` | Queue / toggle inline lyrics / toggle visualizer / enter or leave Cinema |
| `x` / `d` | Mark songs / download options |
| `s` / `i` / `o` | Settings / account / song options |
| `f` / `g` | Search type / Discord status |
| Delete / `[` / `]` | Remove selected song / move up / move down in a playlist or queue |
| Shift+R / Shift+S / Shift+A | Cycle repeat off/queue/song / shuffle / radio after queue |
| `?` / Esc | Help / back |
| `q` / Shift+Q | Close to background / quit completely |

Settings → **Keyboard & mouse → Keyboard and shortcuts** opens a searchable keyboard editor. Choose QWERTY, Spanish, AZERTY, QWERTZ or custom rows. The keyboard map has outlined keys and Shift, Ctrl and Alt layers (F3 or click a modifier); smaller terminals show the searchable list. Click a key to inspect/change it, Enter to record a shortcut, or F6 to type a key name. Conflicts name both actions; blank unbinds. Supports letters, F1–F12, navigation keys, Ctrl+letter and Alt+character. Text-entry menus retain their normal editing keys.

`q` closes to background while music, downloads and integrations continue. Run `tmusic` to reconnect without restarting playback. **Shift+Q** or `tmusic quit` stops the player. Both shortcuts and the close behaviour are customizable.

## Arrange your workspace

Press **F7** or click **Arrange** for a visual preview of your workspace. **F6 → Save layout profile** saves both Browse and Cinema arrangements and panel toggles. Load or delete profiles from the same menu. **Back to default** restores the standard layout without deleting profiles. Profiles are included in settings backups.

- **Select:** click a panel, press its number, or use Tab.
- **Move:** use the arrow keys or the on-screen arrows. Drag a panel onto another panel's highlighted edge to dock it there; outer edges dock against the whole workspace.
- **Resize:** press **+ / -**, or click the size controls. The selected panel shows whether you are changing its width or height.
- **Add / hide:** press **a** to pick a panel or **x** to hide the selected one. **p** opens presets; **0** restores the default layout.
- **Undo:** press **u**. **Enter saves** the whole arrangement; **Esc cancels** it.

Songs, library navigation, lyrics, visualizer, the combined player bar, now playing, progress, controls, queue and download activity can all move. Browse and Cinema keep separate arrangements, included in settings backups. Settings and action dialogs remain overlays.

## Downloads and integrations

**Offline listening:** press `d` to download music, then open **Downloads** to play saved songs. Enable **Settings → Library & downloads → Downloads and offline mode → Offline** to prevent music-service requests.

**Discord:** enable **Settings → Accounts & integrations → Discord → Activity text and privacy → Discord**. Official Discord and Vesktop are supported; enable activity sharing in Discord and arRPC in Vesktop. Press `g` for connection status and a preview. Customize text under **Settings → Accounts & integrations → Discord**, with separate pages for activity, buttons and idle text. Press **g → s** to open these options directly. Artwork, timestamps, links and paused activity have separate options. **Idle activity** shows customizable name, details and state while nothing is playing (or paused track activity is hidden). Context-aware idle text has separate templates for searching, Cinema and offline browsing. It excludes the last song’s metadata, artwork and timestamps; turn it off independently. The included application ID is public; no Discord token is needed.

Discord text placeholders: `{title}`, `{artist}`, `{album}`, `{status}`, `{view}`, `{queue_length}`, `{queue_remaining}`, `{session_minutes}`, `{elapsed}` and `{duration}`. Queue length includes the current song and previous entries; remaining counts entries after the current song. Session minutes count time since tmusic started.

Add up to two custom buttons with a label and HTTP(S) URL. Use `{track_url}` for the current song, or placeholders in links such as `https://www.last.fm/music/{artist}`. Custom buttons take priority over the default YouTube button; Discord displays at most two total. Blank labels or URLs hide a button. **Buttons idle** enables custom links while stopped; track-specific links remain hidden. These are public links, so use public profile or playlist URLs.

**Scrobbling:** open **Settings** and search `scrobble`, `Last.fm`, or `ListenBrainz`.

| Option | Setup |
| --- | --- |
| Pano Scrobbler | Choose **Set up Pano Scrobbler** for free Last.fm or ListenBrainz sign-in without a personal Last.fm key. Installs and opens a separate desktop app; sign in there; tmusic enables its Pano app entry automatically. |
| Rescrobbled | Choose **Set up Rescrobbled** for a lightweight background app that watches only tmusic. Use a free ListenBrainz token, or first connect Last.fm with your own key. |
| Built-in Last.fm | **Connect Last.fm with your own API key** asks for your key and secret. Approve in your browser, then choose **Finish Last.fm connection**. Existing keys scrobble free; creating a new key requires Pro under [Last.fm’s current policy](https://support.last.fm/t/api-update-pro-will-not-be-required-to-use-scrobbling-methods/121188). |
| Built-in ListenBrainz | **Connect ListenBrainz** accepts your free user token; no extra app is needed. |

External apps install automatically when selected, using checksum-verified official releases in tmusic’s user state directory (Pano uses its portable archive). Existing installations are reused. Pano supports Linux x64/ARM64; Rescrobbled’s automatic download supports Linux x64. Pano’s sign-in needs WebKitGTK 6; tmusic offers package-manager installation on Arch, Debian/Ubuntu and Fedora. **Esc** cancels a download.

**tmusic missing from Pano?** Keep both apps open, then search settings for **Connect tmusic to Pano**. This enables tmusic in Pano and refreshes desktop playback discovery. Play a song and reopen Pano’s app list; sign into a listening service in Pano to save plays.

External selection pauses built-in submissions and keeps MPRIS enabled. **Start scrobbler with tmusic** reuses Pano if it is running, otherwise starts it minimized in the tray. Right-click Pano’s tray icon to show its window; no compositor autostart entry is needed. Rescrobbled starts in the background; startup never installs software. **Manage selected scrobbler** reopens it or switches back to built-in connections. Rescrobbled stops with tmusic or offline mode. Pano runs independently: close it when switching providers to avoid duplicate plays, and pause it separately for offline use. Status shows launch information; verify external submissions in the scrobbler or your listening history.

Built-in connections save account tokens in the system keyring. Rescrobbled uses separate private configuration files; existing Rescrobbled settings are untouched. Built-in scrobbling submits tracks longer than 30 seconds after half the track or four minutes, whichever comes first.

Browser sign-in is kept locally between launches. With **Session reconnect** enabled, tmusic saves refreshed cookies and periodically refreshes them from the same browser account. Temporary browser failures keep the existing session. Google can still revoke sessions; no app can guarantee a permanent login.

## Desktop bars

Open **Settings → Desktop bars** for text templates, status symbols, idle visibility, width, colours, click/scroll actions, terminal selection and the isolated mini visualizer.

The standard tray icon appears automatically while tmusic runs, including background playback, and disappears when you quit fully. Left-click opens tmusic; right-click opens your desktop’s native app menu. Customize the icon, clicks and tooltip in **Desktop bars → Tray icon**. No plugin is required; Noctalia or Waybar needs its normal `tray` module enabled.

Optional song widgets show an icon by default. In **Desktop bars → Widget appearance**, choose icon, text, both, or hover text (Noctalia), and customize the icon and colour. Song details remain in the tooltip.

- **Noctalia 5:** choose **Install Noctalia widget** to add it to your first enabled bar automatically. Run setup again to repair an existing installation. Right-click opens a compact player menu: Show, Pause/Continue, Next, Previous, Restart, Stop, Settings and Quit. The widget follows tmusic’s settings; Noctalia controls its placement, size and capsule styling. See [Noctalia widget configuration](https://docs.noctalia.dev/noctalia/bar/widgets/).
- **Waybar:** choose **Export Waybar module**, keep the exported JSON and menu XML together, include the JSON in your Waybar config and add `custom/tmusic` to a module list. Style `#custom-tmusic` and its `.playing`, `.paused`, `.stopped` classes in CSS.
- **Tray:** enable **Tray enabled** for a status icon on Noctalia, Waybar and other StatusNotifierItem hosts. Right-click for Show, playback controls, Settings and Quit. The tray uses a theme icon; the bar widgets show song text and the mini spectrum.
- **Other shells:** MPRIS media widgets work directly. `tmusic bar --watch --json` also supplies streaming text, tooltip, status and progress for custom widgets.

Default bar gestures: left-click play/pause, right-click open tmusic, middle-click next, scroll volume. Customize them in **Bar controls**. Templates support `{title}`, `{artist}`, `{album}`, `{status}`, `{icon}`, `{elapsed}`, `{duration}`, `{queue_length}`, `{volume}` and `{spectrum}`. The spectrum only captures tmusic, never desktop audio. A tray alone does not display a spectrum.

## Command line

```sh
tmusic play "artist song"
tmusic search "artist" --filter albums
tmusic add "another song" --next
tmusic download "song or playlist URL"
tmusic downloads
tmusic pause
tmusic next
tmusic seek 30
tmusic volume 70
tmusic queue
tmusic status
tmusic quit
tmusic bar --watch --json
tmusic settings
tmusic doctor
tmusic completions bash
```

`play` starts background playback if needed. Commands can also control an open UI. Quit a background player before opening the UI. Bash, Zsh and Fish completions are available.

## Local storage

| Data | Default location |
| --- | --- |
| Settings and account sessions | `~/.config/tmusic` |
| Queue and history | `~/.local/state/tmusic` |
| Cache | `~/.cache/tmusic` |
| Downloads | `~/Music/tmusic` |

Account files are private to your user. Settings exports exclude secrets. YouTube compatibility depends on yt-dlp and changes to the service.

## Credits

The compact navigation, song columns, and player strip take visual inspiration from [Drift](https://github.com/drift-hq/drift).
