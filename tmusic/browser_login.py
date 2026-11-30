"""One-action default-browser sign-in, importing only the selected browser's YouTube session."""
import configparser
from pathlib import Path
import subprocess
import threading
import time
import webbrowser
import requests


class SessionNotReady(ValueError):
    """The browser has not saved a usable YouTube login yet."""



def firefox_profile():
    # Match the browser's default profile, not whichever profile wrote cookies last.
    for root in (Path.home()/'.config/mozilla/firefox',Path.home()/'.mozilla/firefox',
                 Path.home()/'.var/app/org.mozilla.firefox/.mozilla/firefox'):
        parser=configparser.ConfigParser()
        parser.read(root/'profiles.ini')
        for section in parser.sections():
            if section.startswith('Install') and parser[section].get('Default'):
                candidate=root/parser[section]['Default']
                if candidate.is_dir(): return str(candidate)
        for section in parser.sections():
            if section.startswith('Profile') and parser[section].get('Default')=='1':
                value=parser[section].get('Path')
                if value:
                    candidate=root/value if parser[section].get('IsRelative','1')=='1' else Path(value)
                    if candidate.is_dir(): return str(candidate)
    return None


def detect(settings):
    browser=settings['browser']
    profile=settings['browser_profile'] or None
    if browser!='auto': return browser,profile or (firefox_profile() if browser=='firefox' else None)
    try:
        desktop=subprocess.check_output(['xdg-settings','get','default-web-browser'],text=True,timeout=2).lower()
    except (OSError,subprocess.SubprocessError): desktop='firefox'
    if 'zen' in desktop or 'librewolf' in desktop:
        name='zen' if 'zen' in desktop else 'librewolf'
        roots=[Path.home()/'.config'/name,Path.home()/('.'+name)]
        roots+=list((Path.home()/'.var/app').glob('*'+name+'*/.config/'+name))
        roots+=list((Path.home()/'.var/app').glob('*'+name+'*/.'+name))
        for root in roots:
            parser=configparser.ConfigParser()
            parser.read(root/'profiles.ini')
            sections=[p for p in parser.sections() if p.startswith('Profile')]
            sections.sort(key=lambda p:parser[p].get('Default','0')!='1')
            for section in sections:
                value=parser[section].get('Path')
                if value:
                    return 'firefox',str(root/value if parser[section].get('IsRelative','1')=='1' else Path(value))
        raise ValueError('Open your default browser once, then retry sign-in')
    for needle,name in [('chromium','chromium'),('brave','brave'),('chrome','chrome'),('edge','edge'),('vivaldi','vivaldi'),('opera','opera')]:
        if needle in desktop: return name,profile
    return 'firefox',profile or firefox_profile()


def sign_in(service,cancel=None,progress=None,timeout=180):
    cancel=cancel or threading.Event()
    if cancel.is_set(): raise InterruptedError('Sign-in cancelled')
    browser,profile=detect(service.settings)
    if not webbrowser.open('https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fmusic.youtube.com%2F'):
        raise ValueError('Could not open your default browser')
    deadline=time.monotonic()+timeout
    last='Finish signing in in your browser. tmusic will connect automatically.'
    while time.monotonic()<deadline and not cancel.is_set():
        if progress: progress(last)
        try:
            return service.connect_browser(browser,profile,cancel)
        except InterruptedError: break
        except SessionNotReady as exc:
            last=str(exc)
        except FileNotFoundError:
            last='No cookies found in '+browser+'. Open a normal window (not private browsing).'
        except PermissionError:
            raise ValueError('Cannot read the browser profile. Check its permissions or choose another profile in Account settings.') from None
        except requests.RequestException:
            raise ValueError('Could not reach YouTube Music. Check your connection, then retry sign-in.') from None
        except Exception as exc:
            from . import diagnostics
            diagnostics.record('Browser sign-in failed',exc)
            raise ValueError('Could not connect the browser session ('+type(exc).__name__+'). Open music.youtube.com, confirm you are signed in, then retry.') from None
        cancel.wait(2)
    if cancel.is_set(): raise InterruptedError('Sign-in cancelled')
    raise ValueError(last+' Sign-in timed out; browser/profile selection is in Settings → Account.')
