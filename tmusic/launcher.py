"""Install the per-user application menu entry."""
from importlib.resources import files
import os
from pathlib import Path
import shutil
import subprocess
import sys


def exec_quote(value):
    if any(c in value for c in '\n\r\x00') or '=' in value:
        raise ValueError('The installation path cannot contain line breaks or an equals sign')
    # Desktop values are unescaped once before Exec arguments are parsed.
    escaped=''.join('\\'+c if c in '\\"`$' else c for c in value)
    return '"'+escaped.replace('\\','\\\\').replace('%','%%')+'"'


def install():
    interpreter=exec_quote(os.path.abspath(sys.executable))
    root=Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')
    if not root.is_absolute(): root=Path.home()/'.local/share'
    applications=root/'applications'
    icons=root/'icons/hicolor/scalable/apps'
    applications.mkdir(parents=True,exist_ok=True)
    icons.mkdir(parents=True,exist_ok=True)
    (icons/'tmusic.svg').write_text(files('tmusic').joinpath('assets/tmusic.svg').read_text(),encoding='utf-8')
    entry=applications/'tmusic.desktop'
    entry.write_text(f'''[Desktop Entry]
Type=Application
Name=tmusic
GenericName=Music Player
Comment=Search and play YouTube Music in your terminal
Exec={interpreter} -m tmusic show
Icon=tmusic
Terminal=false
Categories=AudioVideo;Audio;Music;Player;
Keywords=music;youtube;playlist;audio;terminal;
StartupNotify=false
StartupWMClass=tmusic
''',encoding='utf-8')
    refresh=shutil.which('update-desktop-database')
    if refresh:
        subprocess.run([refresh,str(applications)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
    return entry
