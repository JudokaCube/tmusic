"""Offline library with bounded workers, atomic files and cancellable downloads."""
from .workers import WorkerPool
import copy
import hashlib
import os
from pathlib import Path
import threading
import time
import requests
from . import config


def library(settings):
    root=Path(settings['download_folder']).expanduser()
    records=config.read_json(root/'library.json',{})
    if not isinstance(records,dict): return []
    return [item for item in records.values() if isinstance(item,dict) and Path(item.get('path','')).is_file()]


def local_copy(settings,item):
    root=Path(settings['download_folder']).expanduser()
    records=config.read_json(root/'library.json',{})
    saved=records.get(item.get('id')) if isinstance(records,dict) else None
    return saved if isinstance(saved,dict) and Path(saved.get('path','')).is_file() else None


class Downloads:
    def __init__(self,service):
        self.service=service
        self.settings=service.settings
        self.pool=WorkerPool(max_workers=2,thread_name_prefix='downloads')
        self.lock=threading.RLock()
        self.jobs={}
        self.closed=False

    def add(self,items):
        count=0
        with self.lock:
            for item in items:
                if not item.get('id') or item.get('path') or item.get('kind') not in ('songs','song','videos','video'): continue
                old=self.jobs.get(item['id'])
                if old and old['state'] in ('Queued','Downloading','Complete'): continue
                job={'title':item['title'],'state':'Queued','bytes':0,'total':0,'cancel':threading.Event()}
                self.jobs[item['id']]=job
                self.pool.submit(self.download,copy.deepcopy(item),job)
                count+=1
        return f'{count} download(s) queued'

    def snapshot(self):
        with self.lock: return [{k:v for k,v in job.items() if k!='cancel'} for job in self.jobs.values()]

    def cancel(self):
        with self.lock:
            for job in self.jobs.values():
                if job['state'] in ('Queued','Downloading'):
                    job['cancel'].set()
                    if job['state']=='Queued': job['state']='Cancelled'

    def download(self,item,job):
        part=None
        try:
            if job['cancel'].is_set(): raise InterruptedError()
            existing=local_copy(self.settings,item)
            if existing:
                job['state']='Complete'
                return
            job['state']='Downloading'
            stream=self.service.resolve(item)
            if job['cancel'].is_set(): raise InterruptedError()
            root=Path(self.settings['download_folder']).expanduser()
            root.mkdir(parents=True,exist_ok=True,mode=0o700)
            ext=stream.get('ext','webm')
            if ext not in ('webm','m4a','mp3','ogg','opus','mp4','flac','wav'): ext='audio'
            filename=hashlib.sha256(item['id'].encode()).hexdigest()[:24]+'.'+ext
            destination=root/filename
            part=destination.with_suffix(destination.suffix+'.part')
            with requests.get(stream['url'],headers=stream.get('headers',{}),stream=True,
                              timeout=(10,self.settings['network_timeout'])) as response:
                response.raise_for_status()
                if 'mpegurl' in response.headers.get('Content-Type','').lower():
                    raise ValueError('This live stream cannot be saved as an offline track')
                job['total']=int(response.headers.get('Content-Length',0))
                with part.open('wb') as output:
                    for chunk in response.iter_content(128*1024):
                        if job['cancel'].is_set(): raise InterruptedError()
                        output.write(chunk)
                        job['bytes']+=len(chunk)
                    output.flush()
                    os.fsync(output.fileno())
            if job['total'] and job['bytes']!=job['total']: raise ValueError('Download incomplete; retry it')
            if not job['bytes']: raise ValueError('The server returned an empty file')
            os.replace(part,destination)
            item['path']=str(destination.resolve())
            # Save lyrics/art while still online, so the offline view makes no web requests.
            if self.settings['download_lyrics'] and not job['cancel'].is_set():
                try:
                    doc=self.service.get_lyrics({k:v for k,v in item.items() if k!='path'})
                    if doc.lines:
                        text='\n'.join(f'[{int(line.start)//60:02}:{line.start%60:05.2f}]{line.text}' for line in doc.lines)
                        destination.with_suffix('.lrc').write_text(text)
                    elif doc.plain: destination.with_suffix('.txt').write_text(doc.plain)
                except Exception: pass
            if item.get('art','').startswith('https://') and not job['cancel'].is_set():
                try:
                    from .artwork import load
                    image=load(item['art'],self.settings)
                    art=destination.with_suffix('.jpg')
                    image.save(art)
                    item['art']=art.as_uri()
                except Exception: item['art']=''
            with self.lock:
                records=config.read_json(root/'library.json',{})
                if not isinstance(records,dict): records={}
                records[item['id']]=item
                config.write_json(root/'library.json',records)
            job['state']='Complete'
        except InterruptedError: job['state']='Cancelled'
        except Exception as exc:
            job['state']=str(exc) if isinstance(exc,ValueError) else 'Failed — check connection and retry'
        finally:
            if part: part.unlink(missing_ok=True)

    def close(self):
        self.closed=True
        self.cancel()
        self.pool.shutdown(wait=False,cancel_futures=True)
