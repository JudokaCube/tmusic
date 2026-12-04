"""mpv IPC, queue state and asynchronous playback coordination."""
from .workers import WorkerPool
import copy
import json
import os
from pathlib import Path
import queue
import random
import shutil
import socket
import subprocess
import tempfile
import threading
import time

from . import config, diagnostics, lyrics


class Queue:
    def __init__(self, items=None, index=-1):
        self.items = items or []
        self.index = index if -1 <= index < len(self.items) else -1
        self.back = []

    @property
    def current(self):
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def add(self, items, next=False):
        index = self.index+1 if next else len(self.items)
        self.items[index:index] = copy.deepcopy(items)

    def candidate(self, repeat='off', shuffle=False, manual=False):
        if not self.items: return None
        if repeat == 'one' and not manual and self.index >= 0: return self.index
        if shuffle and len(self.items)>1:
            remaining=[i for i in range(len(self.items)) if i!=self.index and i not in self.back]
            if remaining: return random.choice(remaining)
            if repeat=='all': return random.choice([i for i in range(len(self.items)) if i!=self.index])
            return None
        if self.index+1<len(self.items): return self.index+1
        return 0 if repeat == 'all' else None

    def select(self, index):
        if not 0 <= index < len(self.items): raise ValueError('Track is no longer in the queue')
        if self.index >= 0 and self.index != index: self.back.append(self.index)
        self.index = index

    def remove(self,index):
        if not 0 <= index < len(self.items): raise ValueError('Invalid queue position')
        self.items.pop(index)
        self.back.clear()
        if index <= self.index: self.index -= 1

    def move(self,index,target):
        if not 0 <= index<len(self.items) or not 0 <= target<len(self.items): return
        current = self.current
        self.items.insert(target,self.items.pop(index))
        self.index = next((i for i,x in enumerate(self.items) if x is current), -1)
        self.back.clear()


class MPV:
    def __init__(self, settings):
        if not shutil.which('mpv'): raise RuntimeError('Install mpv to play music')
        self.temp = tempfile.TemporaryDirectory(prefix='tmusic-')
        self.path = str(Path(self.temp.name)/'mpv.sock')
        self.process = subprocess.Popen(['mpv','--no-config','--idle=yes','--no-video','--no-terminal',
            '--audio-display=no','--ao=pulse,pipewire,alsa','--ytdl=no','--gapless-audio=yes','--input-default-bindings=no',
            '--input-ipc-server='+self.path], stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(0.2)
        for _ in range(100):
            try:
                self.socket.connect(self.path)
                break
            except (FileNotFoundError,ConnectionRefusedError):
                if self.process.poll() is not None: raise RuntimeError('mpv could not start')
                time.sleep(.02)
        else:
            self.close()
            raise RuntimeError('mpv did not become ready')
        self.socket.settimeout(None)
        self.lock = threading.Lock()
        self.pending = {}
        self.serial = 0
        self.events = queue.SimpleQueue()
        self.props = {'time-pos':0,'duration':0,'pause':True,'idle-active':True,'paused-for-cache':False,'volume':settings['volume']}
        self.closed = False
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        for index,name in enumerate(self.props): self.command('observe_property',index,name)
        self.apply(settings)

    def _read(self):
        try:
            with self.socket.makefile('r') as file:
                for line in file:
                    data = json.loads(line)
                    ident = data.get('request_id')
                    if ident is not None:
                        with self.lock: waiter = self.pending.pop(ident,None)
                        if waiter: waiter.put(data)
                    if data.get('event') == 'property-change':
                        self.props[data['name']] = data.get('data')
                    elif data.get('event'): self.events.put(data)
        except (OSError,ValueError):
            pass
        finally:
            with self.lock:
                waiters=list(self.pending.values())
                self.pending.clear()
            for waiter in waiters: waiter.put({'error':'connection closed'})
            self.events.put({'event':'disconnected'})

    def command(self,*args):
        waiter = queue.Queue(maxsize=1)
        with self.lock:
            self.serial += 1
            ident = self.serial
            self.pending[ident] = waiter
            try: self.socket.sendall((json.dumps({'command':args,'request_id':ident})+'\n').encode())
            except OSError:
                self.pending.pop(ident,None)
                raise RuntimeError('mpv connection closed') from None
        try: response = waiter.get(timeout=3)
        except queue.Empty:
            with self.lock: self.pending.pop(ident,None)
            raise RuntimeError('mpv did not respond') from None
        if response.get('error') != 'success': raise RuntimeError('mpv: '+response.get('error','command failed'))
        return response.get('data')

    def apply(self, settings):
        for name,value in [('volume',settings['volume']),('speed',settings['speed']),('audio-device',settings['audio_device'])]:
            self.command('set_property',name,value)
        filters = []
        for key,freq in [('bass',100),('mid',1000),('treble',10000)]:
            if settings[key]: filters.append(f'equalizer=f={freq}:t=q:w=1:g={settings[key]}')
        if settings['normalize']: filters.append('dynaudnorm=f=250:g=15')
        self.command('set_property','af',['lavfi=['+','.join(filters)+']'] if filters else [])

    def load(self, stream, append=False, start=0):
        # Headers apply to each loadfile separately so account/session headers cannot leak to other files.
        options = {'start':str(max(0,start))}
        headers = stream.get('headers') or {}
        if headers: options['http-header-fields'] = ','.join(k+': '+str(v).replace(',','\\,') for k,v in headers.items() if '\n' not in str(v))
        self.command('loadfile',stream['url'],'append' if append else 'replace',-1,options)

    def close(self):
        self.closed = True
        if hasattr(self,'socket'):
            try: self.socket.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            self.socket.close()
        if hasattr(self,'process') and self.process.poll() is None:
            self.process.terminate()
            try: self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.temp.cleanup()


class Player:
    def __init__(self, settings, service):
        self.settings, self.service = settings, service
        session = config.read_json(config.STATE/'session.json',{}) if settings['restore_queue'] else {}
        self.queue = Queue(session.get('items',[]),session.get('index',-1))
        self.restore_at = session.get('position',0) if settings['restore_position'] else 0
        self.history = config.read_json(config.STATE/'history.json',[])
        self.engine = MPV(settings)
        self.pool = WorkerPool(max_workers=4,thread_name_prefix='tmusic')
        self.audio_pool = WorkerPool(max_workers=2,thread_name_prefix='tmusic-audio')
        self.lock = threading.RLock()
        self.generation = 0
        self.loading = None
        self.lyric_job = None
        self.document = lyrics.Document()
        self.message = 'Ready — press / to search, or Tab for the menu'
        self.prefetch = None
        self.prepared = None
        self.appended = False
        self.fading = None
        self.playing_item = None
        self.stopped = True
        self.session_started = time.monotonic()
        self.ui_view = 'Background'
        self.started_at = 0
        self.listened = 0.0
        self.scrobbled = False
        self.closed = False
        self.sleep_at = None
        self.last_save = time.monotonic()
        self.on_track = None
        self.on_scrobble = None
        self.seeks = 0
        self.apply_sleep()

    @property
    def position(self): return float(self.engine.props.get('time-pos') or 0)
    @property
    def duration(self): return float(self.engine.props.get('duration') or (self.playing_item or {}).get('duration',0))
    @property
    def paused(self): return bool(self.engine.props.get('pause'))

    def status(self):
        with self.lock:
            return dict(track=self.playing_item,position=self.position,duration=self.duration,
                        status='Stopped' if self.stopped else 'Paused' if self.paused else 'Playing',
                        volume=self.settings['volume'],speed=self.settings['speed'],
                        queue_length=len(self.queue.items),index=self.queue.index,view=self.ui_view,
                        session_seconds=max(0,time.monotonic()-self.session_started),
                        message=self.message,seeks=self.seeks)

    def invalidate(self):
        with self.lock:
            if self.prefetch: self.prefetch[1].cancel()
            self.prefetch = self.prepared = None
            if self.appended:
                self.engine.command('playlist-clear')
            self.appended = False

    def play(self,index=None,start=0):
        with self.lock:
            self.cancel_fade()
            index = self.queue.index if index is None else index
            if index < 0 and self.queue.items: index = 0
            self.queue.select(index)
            self.generation += 1
            if self.loading: self.loading[1].cancel()
            self.invalidate()
            # Keep current audio playing until the replacement URL is ready.
            self.message = 'Loading '+self.queue.current['title']+'…'
            self.loading = (self.generation,self.audio_pool.submit(self.service.resolve,copy.deepcopy(self.queue.current)),start)

    def play_items(self,items,replace=True):
        if not items: raise ValueError('No playable tracks found')
        with self.lock:
            if replace: self.queue = Queue(copy.deepcopy(items))
            else: self.queue.add(items,next=True)
            self.play(0 if replace else self.queue.index+1)

    def pause(self, value=None):
        with self.lock:
            if self.stopped and self.queue.items:
                self.play(start=self.restore_at)
                self.restore_at = 0
            else: self.engine.command('set_property','pause',not self.paused if value is None else value)

    def stop(self):
        with self.lock:
            self.cancel_fade()
            self.generation += 1
            if self.loading: self.loading[1].cancel()
            self.loading = None
            self.invalidate()
            self.engine.command('stop')
            self.stopped = True

    def next(self):
        with self.lock:
            index = self.queue.candidate(self.settings['repeat'],self.settings['shuffle'],manual=True)
            if index is None: self.stop()
            else: self.play(index)

    def previous(self):
        with self.lock:
            if self.position>3: self.seek(0,absolute=True)
            elif self.queue.back:
                target = self.queue.back.pop()
                history = list(self.queue.back)
                self.play(target)
                self.queue.back = history
            elif self.queue.items: self.play(max(0,self.queue.index-1))

    def seek(self,value,absolute=False):
        with self.lock:
            if self.stopped: return
            self.engine.command('seek',max(0,value) if absolute else value,'absolute+exact' if absolute else 'relative+exact')
            self.engine.props['time-pos'] = self.engine.command('get_property','time-pos')
            self.seeks += 1

    def volume(self,value):
        with self.lock:
            self.settings['volume'] = max(0,min(100,int(value)))
            self.engine.command('set_property','volume',self.settings['volume'])

    def apply_sleep(self):
        self.sleep_at = time.monotonic()+60*self.settings['sleep_minutes'] if self.settings['sleep_minutes'] else None

    def cancel_fade(self):
        if self.fading:
            self.fading[0].close()
            self.fading = None
            self.engine.command('set_property','volume',self.settings['volume'])

    def apply(self):
        with self.lock:
            self.engine.apply(self.settings)
            self.invalidate()
            self.apply_sleep()

    def _started(self,item):
        self.playing_item = copy.deepcopy(item)
        self.stopped = False
        self.started_at = int(time.time())
        self.listened = 0
        self.scrobbled = False
        if self.lyric_job: self.lyric_job[1].cancel()
        self.document = lyrics.Document(plain='Looking for lyrics…')
        self.lyric_job = (item['id'],self.pool.submit(self.service.get_lyrics,copy.deepcopy(item))) if self.settings['lyrics'] else None
        self.message = item['title']
        if self.settings['remember_history']:
            self.history = [copy.deepcopy(item)] + self.history[:self.settings['history_limit']-1]
        if self.on_track: self.pool.submit(self.on_track,copy.deepcopy(item))

    def _prepare(self):
        if self.prefetch or self.prepared or self.stopped or self.loading: return
        index = self.queue.candidate(self.settings['repeat'],self.settings['shuffle'])
        if index is not None:
            self.prefetch = (index,self.audio_pool.submit(self.service.resolve,copy.deepcopy(self.queue.items[index])))
        elif self.settings['autoplay'] and self.playing_item and not self.playing_item.get('path'):
            self.prefetch = ('radio',self.pool.submit(self.service.radio,copy.deepcopy(self.playing_item)))

    def tick(self, elapsed=.1):
        with self.lock:
            if self.sleep_at and time.monotonic()>=self.sleep_at:
                if not self.stopped: self.pause(True)
                self.sleep_at = None
                self.message = 'Sleep timer finished'
            if not self.stopped and not self.paused and not self.engine.props.get('paused-for-cache') and not self.engine.props.get('idle-active'):
                self.listened += elapsed
                if not self.scrobbled and self.duration>30 and self.listened>=min(240,self.duration/2):
                    self.scrobbled = True
                    if self.on_scrobble:
                        item=copy.deepcopy(self.playing_item)
                        item['duration']=self.duration
                        self.pool.submit(self.on_scrobble,item,self.started_at)
            # Drain old stop/replacement events before starting a newly resolved stream.
            while not self.engine.events.empty():
                event = self.engine.events.get()
                if event['event'] == 'start-file' and self.appended and self.prepared:
                    index,_ = self.prepared
                    self.queue.select(index)
                    self._started(self.queue.current)
                    self.appended = False
                    self.prepared = None
                elif event['event'] == 'end-file' and event.get('reason') in ('eof','error'):
                    if event.get('reason') == 'error':
                        self.service.forget(self.playing_item)
                        self.message = 'Audio stream failed. Press Space to retry or > for the next track.'
                        self.stopped = True
                    elif not self.appended and not self.loading and not self.stopped:
                        index = self.queue.candidate(self.settings['repeat'],self.settings['shuffle'])
                        if index is None: self.stopped = True
                        else: self.play(index)
                elif event['event'] == 'disconnected' and not self.closed:
                    self.stopped = True
                    self.message = 'mpv disconnected. Restart tmusic.'
            if self.loading and self.loading[1].done():
                generation, future, start = self.loading
                self.loading = None
                if generation == self.generation:
                    try:
                        self.engine.load(future.result(),start=start)
                        self.engine.command('set_property','pause',self.settings['start_paused'])
                        self._started(self.queue.current)
                    except Exception as exc:
                        diagnostics.record('Playback failed',exc)
                        self.message = 'Could not load the requested song. Retry or choose another track.'
                        self.stopped = bool(self.engine.props.get('idle-active',True))
            if self.lyric_job and self.lyric_job[1].done():
                ident,future = self.lyric_job
                self.lyric_job = None
                if self.playing_item and self.playing_item['id']==ident:
                    try: self.document = future.result()
                    except Exception: self.document = lyrics.Document(plain='Lyrics unavailable. Use Actions → Retry lyrics.')
            if self.prefetch and self.prefetch[1].done():
                index,future = self.prefetch
                self.prefetch = None
                try:
                    result = future.result()
                    if index == 'radio':
                        additions = [x for x in result if x['id'] != self.playing_item['id']]
                        self.queue.add(additions)
                        if not additions: self.settings['autoplay'] = False
                        elif self.stopped: self.play(self.queue.index+1)
                    else: self.prepared = (index,result)
                except Exception:
                    self.prepared = ('failed',None)
            if self.prepared and isinstance(self.prepared[0],int) and not self.appended and not self.stopped:
                if not self.settings['crossfade']:
                    # mpv joins consecutive audio files without restarting the output device.
                    self.engine.load(self.prepared[1],append=True)
                    self.appended = True
                elif not self.paused and self.duration-self.position <= self.settings['crossfade'] and self.duration>0:
                    index,stream = self.prepared
                    old = self.engine
                    self.engine = MPV(self.settings)
                    self.engine.command('set_property','volume',0)
                    self.engine.load(stream)
                    self.engine.command('set_property','pause',False)
                    self.fading = (old,time.monotonic(),self.settings['crossfade'])
                    self.queue.select(index)
                    self.prepared = None
                    self._started(self.queue.current)
            if self.fading:
                old,stamp,seconds = self.fading
                if self.paused:
                    stamp += elapsed
                    self.fading = (old,stamp,seconds)
                fraction = min(1,(time.monotonic()-stamp)/seconds)
                old.command('set_property','volume',self.settings['volume']*(1-fraction))
                old.command('set_property','pause',self.paused)
                self.engine.command('set_property','volume',self.settings['volume']*fraction)
                if fraction>=1:
                    old.close()
                    self.fading = None
            if self.position>=2: self._prepare()
            if time.monotonic()-self.last_save>10:
                self.save()
                self.last_save = time.monotonic()

    def save(self):
        config.write_json(config.STATE/'session.json',dict(items=self.queue.items,index=self.queue.index,position=self.position) if self.settings['restore_queue'] else {})
        config.write_json(config.STATE/'history.json',self.history[:self.settings['history_limit']] if self.settings['remember_history'] else [])

    def close(self):
        self.closed = True
        with self.lock:
            self.save()
            self.engine.close()
            if self.fading: self.fading[0].close()
        self.pool.shutdown(wait=False,cancel_futures=True)
        self.audio_pool.shutdown(wait=False,cancel_futures=True)
