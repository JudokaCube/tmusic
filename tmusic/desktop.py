"""Shared bar output, isolated audio spectrum and desktop launch helpers."""
import html
import json
import re
import tomllib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import threading


DEFAULTS=dict(bar_enabled=True,bar_format='{icon} {title} — {artist}',bar_idle='tmusic',
    bar_tooltip='{title} — {artist} | {status} | {elapsed} / {duration} | Queue: {queue_length}',
    bar_play_icon='>',bar_pause_icon='||',bar_stop_icon='-',bar_max_length=48,
    bar_hide_idle=False,bar_visualizer=False,bar_bands=8,bar_glyphs=' ▁▂▃▄▅▆▇█',
    bar_color='primary',bar_left='toggle',bar_right='show',bar_middle='next',
    bar_scroll_up='volume_up',bar_scroll_down='volume_down',tray_enabled=False,
    tray_icon='audio-x-generic',terminal_command='')
BAR_ACTIONS=['toggle','next','previous','restart','stop','show','settings','volume_up','volume_down','quit','none']


def format_text(template,values):
    # Literal replacement avoids format-string attribute access and bad braces.
    template=re.sub(r'\{([^{}]+)\}',lambda match:str(values.get(match[1],match[0])),template)
    return ' '.join(template.split())


def payload(settings,status,spectrum=''):
    item=status.get('track') or {};state=status.get('status','Stopped')
    clock=lambda seconds:f'{int(max(0,seconds or 0))//60}:{int(max(0,seconds or 0))%60:02}'
    values={key:item.get(key,'') for key in ('title','artist','album')}
    values.update(status=state,icon=settings['bar_play_icon'] if state=='Playing' else settings['bar_pause_icon'] if state=='Paused' else settings['bar_stop_icon'],
        elapsed=clock(status.get('position',0)),duration=clock(status.get('duration',0)),
        queue_length=status.get('queue_length',0),volume=status.get('volume',0),spectrum=spectrum)
    text=format_text(settings['bar_format'] if item and state!='Stopped' else settings['bar_idle'],values)
    if spectrum and '{spectrum}' not in settings['bar_format']: text+=' '+spectrum
    text=text[:settings['bar_max_length']]
    if not settings['bar_enabled'] or settings['bar_hide_idle'] and state!='Playing': text=''
    duration=status.get('duration',0)
    return dict(text=html.escape(text),plain=text,tooltip=html.escape(format_text(settings['bar_tooltip'],values)),
        plain_tooltip=format_text(settings['bar_tooltip'],values),alt=state.lower(),**{'class':state.lower()},
        percentage=max(0,min(100,round(100*status.get('position',0)/duration))) if duration else 0,
        color=settings['bar_color'],actions={name:settings['bar_'+name] for name in ('left','right','middle','scroll_up','scroll_down')})


def show(settings,settings_only=False):
    custom=settings['terminal_command']
    if custom: command=shlex.split(custom)
    else:
        command=next(([name,'-e'] for name in ('kitty','foot','alacritty','konsole','xterm') if shutil.which(name)),None)
        if command is None: raise ValueError('Set Terminal command in Settings → Desktop bars')
    subprocess.Popen(command+[sys.executable,'-m','tmusic']+(['settings'] if settings_only else []),
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)


class Bar:
    def __init__(self,player):
        from .visualizer import Visualizer
        self.player=player;self.visuals=Visualizer();self.last_request=0;self.lock=threading.RLock()

    def snapshot(self):
        with self.lock: return self._snapshot()

    def _snapshot(self):
        self.last_request=time.monotonic()
        settings=self.player.settings
        enabled=settings['bar_enabled'] and settings['bar_visualizer'] and not self.player.stopped and not self.player.paused
        cfg=dict(settings,visualizer=enabled,viz_bars=settings['bar_bands'],
                 _viz_pid=self.player.engine.process.pid)
        self.visuals.configure(cfg)
        levels=self.visuals.frame(cfg) if enabled else []
        glyphs=settings['bar_glyphs'] or ' ▁▂▃▄▅▆▇█'
        spectrum=''.join(glyphs[min(len(glyphs)-1,max(0,round(v*(len(glyphs)-1))))] for v in levels)
        return payload(settings,self.player.status(),spectrum)

    def idle(self):
        if self.lock.acquire(blocking=False):
            try:
                if self.visuals.signature and time.monotonic()-self.last_request>3: self.visuals.close();self.visuals.signature=None
            finally: self.lock.release()

    def close(self): self.visuals.close()


def launcher():
    return [sys.executable, '-m', 'tmusic']


def noctalia_command(*args):
    result=subprocess.run(['noctalia','msg',*args],capture_output=True,text=True,timeout=20)
    if result.returncode:
        raise ValueError('Noctalia setup failed: '+(result.stderr.strip() or 'start Noctalia and try again'))
    return result.stdout


def install_noctalia():
    source=Path(__file__).with_name('bar_plugin')
    destination=Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/'noctalia/plugins/tmusic'
    destination.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(source/'plugin.toml',destination/'plugin.toml')
    script=(source/'widget.luau').read_text()
    script=script.replace('local command = {"tmusic"}', 'local command = {'+', '.join(json.dumps(arg) for arg in launcher())+'}')
    script=script.replace('"tmusic bar --watch --json"',json.dumps(shlex.join(launcher())+' bar --watch --json'))
    (destination/'widget.luau').write_text(script)
    noctalia_command('plugins','enable','tmusic/player')
    bars=tomllib.loads(noctalia_command('config-get','bar'))
    widget='tmusic/player:player'
    for name in bars.get('order',[]):
        bar=bars.get(name,{})
        if not bar.get('enabled',True): continue
        if not any(widget in bar.get(side,[]) for side in ('start','center','end')):
            noctalia_command('config-set','bar.'+json.dumps(name)+'.end',json.dumps([widget,*bar.get('end',[])]))
        return 'Added to your Noctalia bar. Left click: play/pause. Right click: open tmusic. Scroll: volume.'
    raise ValueError('Enable a Noctalia bar, then run setup again.')


def waybar_config():
    command=shlex.join(launcher())
    module={'exec':command+' bar --watch --json','return-type':'json',
            'restart-interval':3,'exec-on-event':False,'escape':False}
    for event,gesture in [('on-click','left'),('on-click-right','right'),('on-click-middle','middle'),
                          ('on-scroll-up','scroll_up'),('on-scroll-down','scroll_down')]:
        module[event]=command+' bar-action '+gesture
    return {'custom/tmusic':module}
