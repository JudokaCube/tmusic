import shlex
import shutil
import subprocess
from unittest.mock import patch

import pytest
from tmusic import config, desktop, launcher


def test_launcher_installs_and_repairs_in_xdg_data_home(tmp_path,monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path))
    interpreter='/opt/Music app/.venv/bin/python'
    with patch.object(launcher.sys,'executable',interpreter):
        entry=launcher.install()
        original=entry.read_text()
        entry.write_text('broken')
        assert launcher.install().read_text()==original
    assert entry==tmp_path/'applications/tmusic.desktop'
    assert 'Terminal=false' in original and 'Icon=tmusic' in original
    assert f'Exec="{interpreter}" -m tmusic show' in original
    assert (tmp_path/'icons/hicolor/scalable/apps/tmusic.svg').is_file()
    if shutil.which('desktop-file-validate'):
        subprocess.run(['desktop-file-validate',str(entry)],check=True,capture_output=True)


@pytest.mark.parametrize('path',['/opt/music app/python','/opt/a"b/python','/opt/a$b`c\\d/python','/opt/100%/python'])
def test_exec_path_roundtrip(path):
    value=launcher.exec_quote(path).replace('\\\\','\\')
    assert shlex.split(value.replace('\\`','`').replace('\\$','$'))[0].replace('%%','%')==path


def test_launcher_rejects_entry_injection():
    with pytest.raises(ValueError):launcher.exec_quote('/opt/music\nHidden=true')


def test_desktop_show_uses_configured_terminal_without_shell():
    with patch.object(desktop.subprocess,'Popen') as launch:
        desktop.show(dict(config.DEFAULTS,terminal_command='kitty --title "My music" -e'))
    assert launch.call_args.args[0]==['kitty','--title','My music','-e',desktop.sys.executable,'-m','tmusic']
    assert not launch.call_args.kwargs.get('shell',False)


def test_desktop_show_prefers_desktop_default_terminal():
    with patch.object(desktop.shutil,'which',return_value='/usr/bin/xdg-terminal-exec'),patch.object(desktop.subprocess,'Popen') as launch:
        desktop.show(config.DEFAULTS)
    assert launch.call_args.args[0][0]=='xdg-terminal-exec'


def test_desktop_show_sets_kitty_app_identity():
    with patch.object(desktop.shutil,'which',side_effect=lambda name:'/usr/bin/kitty' if name=='kitty' else None),patch.object(desktop.subprocess,'Popen') as launch:
        desktop.show(config.DEFAULTS)
    assert launch.call_args.args[0][:6]==['kitty','--class','tmusic','--title','tmusic','-e']
