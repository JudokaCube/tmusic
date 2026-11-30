# tmusic

<img src="logo.png" width="120" alt="tmusic logo">

**YouTube Music in your terminal.** A Linux music player with ad-free audio playback, browser sign-in, offline downloads, lyrics and optional Discord activity.

## Installation

Requires **Python 3.11+**, **mpv 0.38+**, and **Node.js or Deno**. For the visualizer, install `parec` or `pw-record`.

```sh
git clone https://github.com/JudokaCube/tmusic.git
cd tmusic
sh install.sh
tmusic
```

Ensure `~/.local/bin` is on your `PATH`. To update, run `git pull` and `sh install.sh` in the repository.

## Getting started

1. Click **Search** or press `/` to find music. Select a result and press **Enter** to play a song or open a collection.
2. Click **Sign in with Google** to connect your browser session and load your playlists. Keep a normal browser window open and sign in at YouTube Music.
3. Press **F6 → Now playing (cinema)** to focus on the song and lyrics, or choose Library, Split or Compact. Split shows your song list beside lyrics. The same menu controls the visualizer.
4. Open **Menu** for playback options, downloads and other features. Shortcuts are optional.
5. Open **Settings** with `s`. Choose a category or **Search all settings**; type to filter results. Changes save immediately. Customize menu borders, selection colours, markers, width and result counts under **Settings → Menus**.

Browser and profile selection are under **Settings → Account**. Rejected browser sessions are renewed automatically when the same account is still signed in; you can turn this off with **Session reconnect**. Connection failures do not remove saved accounts. Google OAuth is a separate, advanced option requiring your own [Google OAuth credentials](https://ytmusicapi.readthedocs.io/en/stable/setup/oauth.html). Its sign-in screen displays the approval code and waits for browser authorization; Esc cancels.

## Features

| Area | Features |
| --- | --- |
| Music | Search songs, albums, artists, videos and playlists; charts, recommendations and your account library |
| Playback | Queue editing, shuffle, repeat, radio, autoplay, gapless playback, optional crossfade and sleep timer |
| Sound | Quality selection, volume, playback speed, EQ, normalization and audio outputs |
| Library | Playlist editing, likes, artist follows, local music, history and saved sessions |
| Downloads | Save a song, selected songs or a full playlist/album, with available lyrics; offline mode |
| Lyrics | Synced and local lyrics, word highlighting, timing adjustment and browser translation |
| Appearance | Themes, library/split/cinema/compact layouts and an audio visualizer |
| Integrations | Discord activity, media keys, MPRIS, notifications, Last.fm and ListenBrainz |
| Settings | Search, categories, presets, configurable shortcuts and backup/restore |

Lyrics and the visualizer are built in. **tlyrics is optional and independent**; it can follow tmusic through MPRIS.

## Controls

Use **Menu**, **View** and **Actions** to explore features with the mouse. The F1–F6 shortcuts are shown on screen. **F1 Help** has short guides for common tasks. The existing letter shortcuts also work. Menus support typing to filter, arrows to choose, **Enter** to select and **Esc** to go back.

| Key | Action |
| --- | --- |
| F1 / F2 / F3 | Help / settings / search |
| F4 / F5 / F6 | Song options / main menu / view and layout |
| `/` / Enter | Search / play or open selection |
| Space / `+` / `-` | Pause / volume up / volume down |
| ← / → | Seek backward / forward |
| `<` / `>` | Previous / next song |
| Tab / `1`–`9` / Ctrl+K | Switch sidebar focus / open section / all pages |
| `e` / `l` / `v` / `c` | Queue / lyrics / visualizer / enter or leave Now playing |
| `x` / `d` | Mark songs / download options |
| `s` / `i` / `a` | Settings / account / song actions |
| `f` / `g` | Search type / Discord status |
| `?` / Esc / `q` | Help / back / quit |

## Downloads and integrations

**Offline listening:** press `d` to download music, then open **Downloads** to play saved songs. Enable **Settings → Downloads → Offline** to prevent music-service requests.

**Discord:** enable **Settings → Discord activity → Discord**. Official Discord and Vesktop are supported; enable activity sharing in Discord and arRPC in Vesktop. Press `g` for connection status and a preview. Customize activity text with `{title}`, `{artist}`, `{album}` and `{status}`. Artwork, timestamps, links and paused activity have separate options. The included application ID is public; no Discord token is needed.

**Scrobbling:** connect Last.fm or ListenBrainz from **Account & integrations**. Last.fm requires API credentials; listening-service tokens use the system keyring.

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
