"""Optional network smoke test: download official apps into a temporary directory."""
from pathlib import Path
import os
import subprocess
import tempfile
import threading
from unittest.mock import patch

from tmusic import config, scrobblers

with tempfile.TemporaryDirectory(prefix='tmusic-scrobbler-test-') as folder:
    config.STATE = Path(folder)
    with patch.object(scrobblers.shutil, 'which', return_value=None):
        for app in ('rescrobbled', 'pano'):
            command = scrobblers.install(app, threading.Event())
            assert command and Path(command).is_file()
            env = dict(os.environ, XDG_DATA_HOME=str(Path(folder)/'desktop-data'), XDG_CONFIG_HOME=str(Path(folder)/'desktop-config'), PANO_KEEP_STDERR='1')
            if app == 'rescrobbled':
                result = subprocess.run([command, '--version'], env=env, capture_output=True, text=True, timeout=15)
                assert result.returncode == 0, (app, result.stderr)
            else:
                # Pano has no --help/--version command; start minimized with isolated data.
                process = subprocess.Popen([command, '--minimized', '--no-update-check', '--data-dir', str(Path(folder)/'pano-data')],
                                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    try:
                        out, err = process.communicate(timeout=5)
                        raise AssertionError(('Pano exited during startup', process.returncode, out, err))
                    except subprocess.TimeoutExpired:
                        assert (Path(folder)/'pano-data').is_dir()
                finally:
                    process.terminate()
                    try: process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.communicate()
            print(app+': official download verified and executable smoke test passed', flush=True)
