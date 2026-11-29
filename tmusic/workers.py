"""Bounded daemon workers: slow remote services must not delay terminal exit."""
from concurrent.futures import Future
import queue
import threading


class WorkerPool:
    def __init__(self,max_workers=4,thread_name_prefix='tmusic'):
        self.queue=queue.Queue()
        self.lock=threading.Lock()
        self.closed=False
        self.threads=[]
        for index in range(max_workers):
            thread=threading.Thread(target=self.run,name=f'{thread_name_prefix}-{index}',daemon=True)
            thread.start()
            self.threads.append(thread)

    def submit(self,fn,*args,**kwargs):
        with self.lock:
            if self.closed: raise RuntimeError('Worker pool is closed')
            future=Future()
            self.queue.put((future,fn,args,kwargs))
            return future

    def run(self):
        while True:
            task=self.queue.get()
            if task is None: return
            future,fn,args,kwargs=task
            if not future.set_running_or_notify_cancel(): continue
            try: future.set_result(fn(*args,**kwargs))
            except BaseException as exc: future.set_exception(exc)

    def shutdown(self,wait=True,cancel_futures=False):
        with self.lock:
            if not self.closed:
                self.closed=True
                if cancel_futures:
                    while True:
                        try: task=self.queue.get_nowait()
                        except queue.Empty: break
                        if task is not None: task[0].cancel()
                for _ in self.threads: self.queue.put(None)
        if wait:
            for thread in self.threads: thread.join()
