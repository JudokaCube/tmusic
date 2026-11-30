# tmusic

<img src="logo.png" width="120" alt="tmusic logo">

A terminal YouTube Music player for Linux. Direct audio through mpv, without YouTube ad playback. Lyrics and the visualizer are built in; tlyrics is a separate, optional app.

## Install

Install Python 3.11+, mpv 0.38+, and Node or Deno, then:

```sh
git clone https://github.com/JudokaCube/tmusic.git
cd tmusic
sh install.sh
tmusic
```

Add `~/.local/bin` to PATH if needed. The visualizer uses `parec` or `pw-record`.

## Controls

Click the sidebar and buttons, or use these keys. Tab focuses the sidebar; arrows choose a page and Enter opens it. Esc returns to your previous view and preserves results. Menus support typing to filter.

| Key | Action |
| --- | --- |
| `/`, Enter | Search, play/open selection |
| Space, `+` / `-` | Pause, change volume |
| ← / →, `<` / `>` | Seek, previous/next song |
| `e`, `l`, `v` | Queue, lyrics, visualizer |
| `x`, `d` | Select songs, download menu |
| `c` | Cycle library, split, cinema and compact layouts |
| `i`, `s`, `a`, `g` | Google sign-in/account, settings, more actions, Discord status/test |
| Tab, `1`–`9`, Ctrl+K | Switch sidebar/songs, open numbered section, all pages |
| `f` | Change search type (songs, albums, artists, videos or playlists) |
| Esc, `q` | Back, quit |

Settings have categories, search, presets, backup/restore and configurable shortcuts. Changes save immediately.

## Features

- Search songs, videos, albums, artists and playlists; recommendations, charts and account library.
- Edit playlists and queues, like songs, follow artists, radio, shuffle, repeat and autoplay.
- Continuous audio while the next selection loads, cached stream URLs, gapless playback, optional crossfade, quality selection, EQ, normalization, playback speed and audio outputs.
- Album/song artwork, themes, cinema view, audio visualizer and responsive layouts.
- Synced lyrics, local lyric files, word highlighting, timing adjustment and browser translation. tlyrics can follow tmusic through MPRIS.
- Download one song, marked songs or a whole playlist/album. Saved audio, available lyrics and artwork work offline; enable **Settings → Downloads → Offline** to prevent service requests.
- Local music, saved sessions, listening history, sleep timer, media keys and optional notifications.
- Optional Discord activity, Last.fm and ListenBrainz scrobbling.

## Accounts and Discord

Click **Sign in with Google** at the top, or press **i**, then finish signing in in your default browser, and tmusic imports the YouTube session automatically and opens your playlists. No copied headers or OAuth client IDs are needed for this flow. Keep a normal browser window open. Browser/profile selection, multiple account slots, reconnect and optional OAuth are under **Account & integrations**. Locked or unsupported browser profiles may need manual profile selection. Only YouTube cookies are saved, with private file permissions. This connects the signed-in YouTube browser session; it is not a Google OAuth consent flow. OAuth remains an advanced option requiring your own app credentials.

Press **g** for live Discord status, **e** to enable sharing, or **t** for a 30-second preview. Check your full Discord profile, rather than the account menu. Activity must be enabled in tmusic; it is off by default. The application ID is included. tmusic reconnects automatically and refreshes activity while playing. Official Discord and Vesktop are supported; enable activity sharing in Discord and arRPC in Vesktop. Custom name, details and state accept `{title}`, `{artist}`, `{album}` and `{status}`. Artwork, timestamps, links and paused activity can be toggled separately.

Connect Last.fm or ListenBrainz under **Account & integrations**. Last.fm needs your API credentials; listening-service tokens use the system keyring.

## Commands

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
tmusic settings
tmusic doctor
tmusic completions bash
```

`play` starts background playback if needed; commands also control an open UI. Quit a background player before opening the UI. Bash, Zsh and Fish completions are available.

Settings: `~/.config/tmusic`. Sessions/history: `~/.local/state/tmusic`. Cache: `~/.cache/tmusic`. Downloads: `~/Music/tmusic` by default. Settings exports exclude secrets. Update with `git pull` and `sh install.sh`; YouTube compatibility depends on yt-dlp and the service.
