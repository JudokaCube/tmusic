"""MPRIS2 media-player interface, including precise lyric timing."""
import asyncio
import threading
from dbus_next import Variant, PropertyAccess
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface, method, dbus_property, signal

PATH = '/org/mpris/MediaPlayer2'


class Root(ServiceInterface):
    def __init__(self): super().__init__('org.mpris.MediaPlayer2')
    @method()
    def Raise(self): pass
    @method()
    def Quit(self): pass
    @dbus_property(access=PropertyAccess.READ)
    def CanQuit(self) -> 'b': return False
    @dbus_property(access=PropertyAccess.READ)
    def CanRaise(self) -> 'b': return False
    @dbus_property(access=PropertyAccess.READ)
    def HasTrackList(self) -> 'b': return False
    @dbus_property(access=PropertyAccess.READ)
    def Identity(self) -> 's': return 'tmusic'
    @dbus_property(access=PropertyAccess.READ)
    def DesktopEntry(self) -> 's': return 'tmusic'
    @dbus_property(access=PropertyAccess.READ)
    def SupportedUriSchemes(self) -> 'as': return []
    @dbus_property(access=PropertyAccess.READ)
    def SupportedMimeTypes(self) -> 'as': return []


class Media(ServiceInterface):
    def __init__(self,player):
        super().__init__('org.mpris.MediaPlayer2.Player')
        self.player = player
    @method()
    def PlayPause(self): self.player.pause()
    @method()
    def Play(self): self.player.pause(False)
    @method()
    def Pause(self):
        if not self.player.stopped: self.player.pause(True)
    @method()
    def Stop(self): self.player.stop()
    @method()
    def Next(self): self.player.next()
    @method()
    def Previous(self): self.player.previous()
    @method()
    def Seek(self, Offset: 'x'): self.player.seek(Offset/1e6)
    @method()
    def SetPosition(self, TrackId: 'o', Position: 'x'):
        if TrackId == self.track_id() and Position>=0: self.player.seek(Position/1e6,absolute=True)
    @signal()
    def Seeked(self,Position:'x') -> 'x': return Position
    def track_id(self):
        item = self.player.playing_item
        import hashlib
        return '/org/mpris/MediaPlayer2/track/'+hashlib.sha256(item['id'].encode()).hexdigest() if item else '/org/mpris/MediaPlayer2/TrackList/NoTrack'
    @dbus_property(access=PropertyAccess.READ)
    def PlaybackStatus(self) -> 's': return self.player.status()['status']
    @dbus_property(access=PropertyAccess.READ)
    def Metadata(self) -> 'a{sv}':
        item = self.player.playing_item
        if not item: return {}
        from pathlib import Path
        pid=getattr(getattr(self.player.engine,'process',None),'pid',0)
        pid=pid if isinstance(pid,int) and pid>0 else 0
        return {'tmusic:audioPid':Variant('u',pid),'mpris:trackid':Variant('o',self.track_id()),'mpris:length':Variant('x',int(self.player.duration*1e6)),
            'xesam:title':Variant('s',item['title']),'xesam:artist':Variant('as',[item['artist']]),
            'xesam:album':Variant('s',item['album']),'mpris:artUrl':Variant('s',item['art']),
            'xesam:url':Variant('s',Path(item['path']).as_uri() if item.get('path') else 'https://music.youtube.com/watch?v='+item['id'])}
    @dbus_property(access=PropertyAccess.READ)
    def Position(self) -> 'x': return int(self.player.position*1e6)
    @dbus_property()
    def Volume(self) -> 'd': return self.player.settings['volume']/100
    @Volume.setter
    def Volume(self,value:'d'): self.player.volume(value*100)
    @dbus_property()
    def Rate(self) -> 'd': return float(self.player.settings['speed'])
    @Rate.setter
    def Rate(self,value:'d'):
        if .5<=value<=2:
            self.player.settings['speed'] = value
            self.player.engine.command('set_property','speed',value)
    @dbus_property(access=PropertyAccess.READ)
    def MinimumRate(self) -> 'd': return .5
    @dbus_property(access=PropertyAccess.READ)
    def MaximumRate(self) -> 'd': return 2.0
    @dbus_property()
    def Shuffle(self) -> 'b': return self.player.settings['shuffle']
    @Shuffle.setter
    def Shuffle(self,value:'b'):
        self.player.settings['shuffle'] = value
        self.player.invalidate()
    @dbus_property()
    def LoopStatus(self) -> 's': return {'off':'None','one':'Track','all':'Playlist'}[self.player.settings['repeat']]
    @LoopStatus.setter
    def LoopStatus(self,value:'s'):
        if value in ('None','Track','Playlist'):
            self.player.settings['repeat'] = {'None':'off','Track':'one','Playlist':'all'}[value]
            self.player.invalidate()
    @dbus_property(access=PropertyAccess.READ)
    def CanGoNext(self) -> 'b': return bool(self.player.queue.items)
    @dbus_property(access=PropertyAccess.READ)
    def CanGoPrevious(self) -> 'b': return bool(self.player.queue.items)
    @dbus_property(access=PropertyAccess.READ)
    def CanPlay(self) -> 'b': return bool(self.player.queue.items)
    @dbus_property(access=PropertyAccess.READ)
    def CanPause(self) -> 'b': return not self.player.stopped
    @dbus_property(access=PropertyAccess.READ)
    def CanSeek(self) -> 'b': return not self.player.stopped
    @dbus_property(access=PropertyAccess.READ)
    def CanControl(self) -> 'b': return True


class MPRIS:
    def __init__(self,player):
        self.player = player
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever,daemon=True)
        self.thread.start()
        self.previous = None
        self.seeks = player.seeks
        self.bus = None
        try: asyncio.run_coroutine_threadsafe(self.start(),self.loop).result(timeout=4)
        except Exception:
            self.close()
            raise
    async def start(self):
        self.bus = await MessageBus().connect()
        self.media = Media(self.player)
        self.bus.export(PATH,Root())
        self.bus.export(PATH,self.media)
        await self.bus.request_name('org.mpris.MediaPlayer2.tmusic')
        from .tray import Tray
        self.tray=Tray(self.bus,self.player)
        self.tray_task=None
    def update(self):
        if not self.bus or not self.bus.connected:
            raise RuntimeError('Desktop media connection was closed')
        if self.tray_task is None or self.tray_task.done():
            if self.tray_task is not None:
                try: self.tray_task.result()
                except Exception: pass
            self.tray_task=asyncio.run_coroutine_threadsafe(self.tray.update(),self.loop)
        state = self.player.status()
        signature = (state['status'],(state['track'] or {}).get('id'),state['volume'],state['speed'],
                     state['duration'],getattr(self.player.engine.process,'pid',0),self.player.settings['repeat'],self.player.settings['shuffle'])
        if signature!=self.previous:
            self.previous = signature
            self.loop.call_soon_threadsafe(lambda:self.media.emit_properties_changed({
                name:getattr(self.media,name) for name in ('PlaybackStatus','Metadata','Volume','Rate','LoopStatus','Shuffle','CanPlay','CanPause','CanSeek')}))
        if self.seeks!=self.player.seeks:
            self.seeks = self.player.seeks
            self.loop.call_soon_threadsafe(self.media.Seeked,int(self.player.position*1e6))
    def close(self):
        if getattr(self,'tray_task',None): self.tray_task.cancel()
        if getattr(self,'tray',None): self.loop.call_soon_threadsafe(self.tray.close)
        if self.bus: self.loop.call_soon_threadsafe(self.bus.disconnect)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=2)
