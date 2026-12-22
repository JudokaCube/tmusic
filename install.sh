#!/bin/sh
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
[ "$(uname -s)" = Linux ] || { echo 'tmusic currently supports Linux.' >&2; exit 1; }
[ "$(id -u)" != 0 ] || { echo 'Run this installer without sudo.' >&2; exit 1; }
target="$HOME/.local/bin/tmusic"
if [ -e "$target" ] && [ "$(readlink "$target" || true)" != "$src/.venv/bin/tmusic" ]; then
    echo 'An unrelated tmusic command already exists; it was not changed.' >&2
    exit 1
fi
command -v mpv >/dev/null || { echo 'Install mpv first.' >&2; exit 1; }
python3 -m venv "$src/.venv"
"$src/.venv/bin/python" -m pip install "$src"
mkdir -p "$HOME/.local/bin"
ln -sf "$src/.venv/bin/tmusic" "$target"
"$src/.venv/bin/tmusic" install-desktop
echo 'Installed tmusic. Open it from your app launcher or run tmusic.'
