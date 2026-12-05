"""Keep bar clients connected across player restarts and socket failures."""
import json
import time

from . import config
from .control import request
from .desktop import payload


def snapshot(settings):
    try:
        result=request('bar',timeout=2)
        if not isinstance(result,dict): raise ValueError('Invalid bar response')
        if 'display' not in result:
            return payload(settings,request('status',timeout=2))
        return result
    except (RuntimeError,OSError,ValueError):
        # A spectrum failure must not make a playing track look stopped.
        try: return payload(settings,request('status',timeout=2))
        except (RuntimeError,OSError,ValueError): pass
        result=payload(settings,{'status':'Stopped'})
        result.update(connected=False,visible=False,text='',plain='')
        result['plain_tooltip']='tmusic is not connected · right-click for controls'
        result['tooltip']=result['plain_tooltip']
        return result


def watch(settings,continuous=True,json_output=True):
    signature=None
    while True:
        # Avoid parsing and validating all settings for every spectrum frame.
        try:
            path=config.ROOT/'settings.json'
            stat=path.stat()
            current=(stat.st_mtime_ns,stat.st_size)
            if current!=signature:
                settings=config.load();signature=current
        except (OSError,ValueError): pass
        result=snapshot(settings)
        try:
            print(json.dumps(result,ensure_ascii=False) if json_output else result['plain'],flush=True)
        except BrokenPipeError: return
        if not continuous: return
        time.sleep(result.get('interval',.5))
