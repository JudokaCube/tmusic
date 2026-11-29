"""Command-line entry point and background player startup."""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

from . import __version__, config, diagnostics
from .runtime import Runtime, request
from .service import Service

COMMANDS=['play','pause','toggle','next','previous','stop','seek','volume','queue','add',
          'status','search','download','downloads','login','settings','shuffle','repeat','quit','daemon','doctor','completions']

def main():
    parser=argparse.ArgumentParser(prog='tmusic',description='YouTube Music in your terminal')
    parser.add_argument('--version',action='version',version='tmusic '+__version__)
    parser.add_argument('command',nargs='?',choices=COMMANDS)
    parser.add_argument('value',nargs='*')
    parser.add_argument('--json',action='store_true',help='Print JSON')
    parser.add_argument('--next',action='store_true',help='Add immediately after the current track')
    parser.add_argument('--absolute',action='store_true',help='Seek to an absolute time in seconds')
    parser.add_argument('--oauth',action='store_true',help='Use Google OAuth for login')
    parser.add_argument('--connect',action='store_true',help='Import the selected browser’s YouTube session')
    parser.add_argument('--filter',choices=['songs','videos','albums','artists','playlists'],default='songs')
    args=parser.parse_args()
    try:
        settings=config.load()
        diagnostics.configure(settings)
        service=Service(settings)
        value=' '.join(args.value)
        if args.command=='doctor':
            import shutil
            checks={name:bool(shutil.which(name)) for name in ('mpv','node','deno','parec','pw-record','notify-send')}
            checks.update(account_connected=service.connected(),dbus_session=bool(os.environ.get('DBUS_SESSION_BUS_ADDRESS')),
                          discord_configured=bool(settings['discord_client_id']))
            print(json.dumps(checks,indent=2))
            return
        if args.command=='completions':
            shell=value or 'bash'
            if shell=='bash': print("complete -W '"+' '.join(COMMANDS)+"' tmusic")
            elif shell=='zsh': print('#compdef tmusic\n_arguments "1:command:('+ ' '.join(COMMANDS)+')" "*:value:_files"')
            elif shell=='fish':
                for command in COMMANDS: print('complete -c tmusic -f -a '+command)
            else: raise ValueError('Choose bash, zsh or fish')
            return
        if args.command=='search':
            if not value: raise ValueError('Enter a search query')
            results=service.search(value,args.filter)
            if args.json: print(json.dumps(results,indent=2,ensure_ascii=False))
            else:
                for i,item in enumerate(results,1): print(f"{i}. {item['title']} — {item['artist']}")
            return
        if args.command=='downloads':
            from .downloads import library
            results=library(settings)
            if args.json: print(json.dumps(results,indent=2,ensure_ascii=False))
            else:
                for item in results: print(f"{item['title']} — {item['artist']}\n  {item['path']}")
            return
        if args.command=='download':
            if not value: raise ValueError('Enter a song query or playlist URL')
            from .downloads import Downloads
            results=service.search(value,args.filter)
            if not results: raise ValueError('No matching music found')
            if 'list=' not in value: results=results[:1]
            items=[]
            for item in results:
                items.extend([item] if item['id'] else service.expand(item))
            manager=Downloads(service)
            try:
                print(manager.add(items),flush=True)
                while any(job['state'] in ('Queued','Downloading') for job in manager.snapshot()): time.sleep(.2)
                jobs=manager.snapshot()
                for job in jobs: print(job['title']+': '+job['state'])
                if any(job['state']!='Complete' for job in jobs): raise ValueError('Some downloads failed')
            finally: manager.close()
            return
        if args.command=='login':
            if args.oauth: service.oauth()
            elif args.connect: print(service.connect_browser())
            else: print(service.login_browser())
            return
        if args.command in (None,'daemon','settings'):
            runtime=Runtime(settings)
            def stop(*_): runtime.stop.set()
            signal.signal(signal.SIGTERM,stop)
            try:
                if args.command=='daemon':
                    while not runtime.stop.wait(.5): pass
                else:
                    if not sys.stdin.isatty(): raise ValueError('An interactive terminal is required. Use tmusic play to start background playback.')
                    import curses
                    from .ui import UI
                    def run(screen):
                        app=UI(screen,runtime.player,runtime.integrations)
                        if args.command=='settings': app.settings_menu()
                        else:
                            # Remote quit also exits the terminal cleanly.
                            old_poll=app.poll
                            def poll():
                                old_poll()
                                if runtime.stop.is_set(): app.running=False
                            app.poll=poll
                            app.run()
                    curses.wrapper(run)
            finally: runtime.close()
            return
        data={}
        if args.command in ('play','add'): data.update(query=value,next=args.next)
        if args.command in ('seek','volume','repeat'):
            if not value: raise ValueError('A value is required')
            data.update(value=value,absolute=args.absolute)
        try: result=request(args.command,**data)
        except RuntimeError as exc:
            if str(exc)!='tmusic is not running' or args.command not in ('play','add'): raise
            subprocess.Popen([sys.executable,'-m','tmusic','daemon'],stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            for _ in range(100):
                time.sleep(.05)
                try:
                    request('status')
                    break
                except RuntimeError: pass
            else: raise RuntimeError('Could not start tmusic. Run tmusic doctor to check dependencies.')
            result=request(args.command,**data)
        if args.json or args.command in ('status','queue'): print(json.dumps(result,indent=2,ensure_ascii=False))
        elif isinstance(result,dict): print(result.get('message','Done'))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        diagnostics.record('Command failed',exc)
        print('tmusic: '+(str(exc) if isinstance(exc,(ValueError,RuntimeError,OSError)) else 'Request failed. Check your connection or account.'),file=sys.stderr)
        raise SystemExit(1)
