"""StatusNotifierItem tray controls for Noctalia, Waybar and compatible shells."""
from dbus_next.aio import MessageBus
from dbus_next import Variant, PropertyAccess, Message, MessageType
from dbus_next.service import ServiceInterface, dbus_property, method, signal
from .desktop import payload

READ=PropertyAccess.READ


class Menu(ServiceInterface):
    ITEMS={1:('Show tmusic','show'),2:('Play / pause','toggle'),3:('Previous','previous'),
           4:('Next','next'),5:('Restart song','restart'),8:('Stop','stop'),6:('Settings','settings'),7:('Quit tmusic','quit')}
    def __init__(self,player): super().__init__('com.canonical.dbusmenu');self.player=player
    @dbus_property(access=READ)
    def Version(self)->'u': return 3
    @dbus_property(access=READ)
    def TextDirection(self)->'s': return 'ltr'
    @dbus_property(access=READ)
    def Status(self)->'s': return 'normal'
    @dbus_property(access=READ)
    def IconThemePath(self)->'as': return []
    def properties(self,ident):
        if ident==0: return {'children-display':Variant('s','submenu')}
        if ident not in self.ITEMS: return {}
        label=self.ITEMS[ident][0]
        if ident==2: label='Pause' if self.player.status()['status']=='Playing' else 'Continue'
        return {'label':Variant('s',label),'enabled':Variant('b',True),'visible':Variant('b',True)}
    @method()
    def GetLayout(self,ParentId:'i',RecursionDepth:'i',PropertyNames:'as')->'u(ia{sv}av)':
        children=[Variant('(ia{sv}av)',[i,self.properties(i),[]]) for i in self.ITEMS] if ParentId==0 and RecursionDepth!=0 else []
        return [1,[ParentId,self.properties(ParentId),children]]
    @method()
    def GetGroupProperties(self,Ids:'ai',PropertyNames:'as')->'a(ia{sv})':
        return [[i,self.properties(i)] for i in (Ids or list(self.ITEMS))]
    @method()
    def GetProperty(self,Id:'i',Name:'s')->'v': return self.properties(Id).get(Name,Variant('s',''))
    @method()
    def Event(self,Id:'i',EventId:'s',Data:'v',Timestamp:'u'):
        if EventId=='clicked' and Id in self.ITEMS: self.player.desktop_action(self.ITEMS[Id][1])
    @method()
    def EventGroup(self,Events:'a(isvu)')->'ai':
        for event in Events: self.Event(*event)
        return []
    @method()
    def AboutToShow(self,Id:'i')->'b': return True
    @method()
    def AboutToShowGroup(self,Ids:'ai')->'aiai': return [Ids,[]]
    @signal()
    def LayoutUpdated(self,revision:'u',parent:'i')->'ui': return [revision,parent]


class Item(ServiceInterface):
    def __init__(self,player): super().__init__('org.kde.StatusNotifierItem');self.player=player
    @dbus_property(access=READ)
    def Category(self)->'s': return 'ApplicationStatus'
    @dbus_property(access=READ)
    def Id(self)->'s': return 'tmusic'
    @dbus_property(access=READ)
    def Title(self)->'s': return 'tmusic'
    @dbus_property(access=READ)
    def Status(self)->'s': return 'Active' if self.player.settings['tray_enabled'] else 'Passive'
    @dbus_property(access=READ)
    def WindowId(self)->'i': return 0
    @dbus_property(access=READ)
    def IconName(self)->'s': return self.player.settings['tray_icon']
    @dbus_property(access=READ)
    def IconPixmap(self)->'a(iiay)': return []
    @dbus_property(access=READ)
    def OverlayIconName(self)->'s': return ''
    @dbus_property(access=READ)
    def OverlayIconPixmap(self)->'a(iiay)': return []
    @dbus_property(access=READ)
    def AttentionIconName(self)->'s': return ''
    @dbus_property(access=READ)
    def AttentionIconPixmap(self)->'a(iiay)': return []
    @dbus_property(access=READ)
    def AttentionMovieName(self)->'s': return ''
    @dbus_property(access=READ)
    def ToolTip(self)->'(sa(iiay)ss)':
        status=self.player.status()
        settings=dict(self.player.settings,bar_tooltip=self.player.settings['tray_tooltip'])
        tip=payload(settings,status)['plain_tooltip'] if status.get('track') else 'Running in the background'
        return [self.IconName,[],'tmusic',tip]
    @dbus_property(access=READ)
    def ItemIsMenu(self)->'b': return False
    @dbus_property(access=READ)
    def Menu(self)->'o': return '/MenuBar'
    @method()
    def Activate(self,x:'i',y:'i'): self.player.desktop_action(self.player.settings['tray_left'])
    @method()
    def SecondaryActivate(self,x:'i',y:'i'): self.player.desktop_action(self.player.settings['tray_middle'])
    @method()
    def ContextMenu(self,x:'i',y:'i'): pass
    @method()
    def Scroll(self,delta:'i',orientation:'s'):
        if orientation=='vertical' and delta:
            self.player.desktop_action(self.player.settings['bar_scroll_up' if delta>0 else 'bar_scroll_down'])
    @signal()
    def NewTitle(self): pass
    @signal()
    def NewIcon(self): pass
    @signal()
    def NewToolTip(self): pass
    @signal()
    def NewStatus(self,status:'s')->'s': return status


class Tray:
    def __init__(self,bus,player):
        self.bus=None;self.player=player;self.item=Item(player);self.menu=Menu(player)
        self.owner=None;self.previous=None;self.exported=False

    async def update(self):
        enabled=self.player.settings['tray_enabled']
        if not enabled:
            if self.exported:
                self.close()
            return
        if self.bus is not None and not self.bus.connected: self.close()
        if not self.exported:
            self.bus=await MessageBus().connect()
            self.bus.export('/StatusNotifierItem',self.item);self.bus.export('/MenuBar',self.menu);self.exported=True
        result=await self.bus.call(Message(destination='org.freedesktop.DBus',path='/org/freedesktop/DBus',
            interface='org.freedesktop.DBus',member='GetNameOwner',signature='s',body=['org.kde.StatusNotifierWatcher']))
        owner=result.body[0] if result.message_type==MessageType.METHOD_RETURN else None
        if owner and owner!=self.owner:
            result=await self.bus.call(Message(destination=owner,path='/StatusNotifierWatcher',interface='org.kde.StatusNotifierWatcher',
                member='RegisterStatusNotifierItem',signature='s',body=['/StatusNotifierItem']))
            if result.message_type==MessageType.METHOD_RETURN: self.owner=owner
        elif not owner: self.owner=None
        current=(self.item.Title,self.item.ToolTip,self.item.IconName,self.item.Status,self.player.status()['status'])
        previous=self.previous
        if previous is None or current[0]!=previous[0]: self.item.NewTitle()
        if previous is None or current[1]!=previous[1]: self.item.NewToolTip()
        if previous is None or current[2]!=previous[2]: self.item.NewIcon()
        if previous is None or current[3]!=previous[3]: self.item.NewStatus(current[3])
        if previous is None or current[4]!=previous[4]: self.menu.LayoutUpdated(1,0)
        self.previous=current

    def close(self):
        if self.bus: self.bus.disconnect()
        self.bus=None;self.exported=False;self.owner=None;self.previous=None
