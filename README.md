# tmusic

A friendly terminal YouTube Music player for Linux. Direct audio playback through mpv, without YouTube ad playback.

## Install

Install Python 3.11+, mpv 0.38+, and a JavaScript runtime supported by yt-dlp (Deno recommended; Node is also supported), then:

```sh
git clone https://github.com/JudokaCube/tmusic.git
cd tmusic
sh install.sh
tmusic
```

Add `~/.local/bin` to your PATH if needed. The optional visualizer uses `parec` (PulseAudio) or `pw-record` (PipeWire).

## Use

Arrow keys select, Enter plays or opens, and Tab opens navigation. Space pauses, left/right seek, and +/- change volume. Press **a** for actions, **s** for settings, **/** to search, **q** for the queue, **l** for lyrics, **v** for the visualizer, or **F10** to quit. Shortcuts are configurable.

- Search songs, videos, albums, artists and playlists; browse recommendations, charts and your library.
- Queue editing, shuffle, repeat, radio, autoplay, gapless playback and optional crossfade.
- Create and edit playlists, like songs, follow artists, and manage your library.
- Built-in synced lyrics, local lyric files, word highlighting and browser translation.
- Themes, album artwork, spectrum visualizer, equalizer, normalization and output selection.
- Local music, session restoration, listening history and sleep timer.
- Media keys and MPRIS, optional notifications, Discord activity, Last.fm and ListenBrainz.

### Account

Open **Tab → Account & integrations → Sign in with default browser**. Sign in to YouTube Music, then choose **Connect signed-in browser**. Select that browser and profile in Account settings first. Only YouTube cookies are saved, in private files under `~/.config/tmusic`. Multiple named account slots are supported.

OAuth is also available with your own Google TV/limited-input client ID and secret in Account settings. OAuth opens the default browser. Browser sessions may need reconnecting after they expire.

### Discord and scrobbling

Discord activity is off by default. Create a Discord application named `tmusic`, enter its Application ID in **Settings → Discord activity**, and enable it. The Discord desktop app must be running. Artist, album, artwork, timestamps, links and paused activity can be toggled individually.

Connect ListenBrainz or Last.fm through **Account & integrations**, then enable scrobbling in settings. Last.fm requires an API key and secret. Listening-service tokens are stored in the system keyring.

### Commands

```sh
tmusic play "artist song"
tmusic search "artist" --filter albums
tmusic add "another song" --next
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

`play` starts a background player if needed. Commands also control an open terminal UI. Quit the background player before opening a new UI. Shell completions are available for Bash, Zsh and Fish.

Lyrics and the visualizer are built in; tlyrics is not required. The separate tlyrics app can follow tmusic through MPRIS.

Settings live in `~/.config/tmusic`, session/history in `~/.local/state/tmusic`, and cache in `~/.cache/tmusic`. Settings backups exclude client secrets. YouTube availability depends on the service and yt-dlp; update dependencies with `.venv/bin/pip install --upgrade .` when needed.
