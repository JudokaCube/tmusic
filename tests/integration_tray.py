"""Exercise the tray protocol against an isolated D-Bus watcher."""
import asyncio
import copy
from unittest.mock import Mock
from dbus_next import Variant
from dbus_next.aio import MessageBus
from dbus_next.service import ServiceInterface,method
from tmusic import config
from tmusic.tray import Tray

class Watcher(ServiceInterface):
    def __init__(self): super().__init__('org.kde.StatusNotifierWatcher');self.registrations=[]
    @method()
    def RegisterStatusNotifierItem(self,service:'s'):self.registrations.append(service)

async def main():
    bus=await MessageBus().connect();watcher=Watcher()
    bus.export('/StatusNotifierWatcher',watcher);await bus.request_name('org.kde.StatusNotifierWatcher')
    player=Mock();player.settings=dict(config.DEFAULTS,tray_enabled=True)
    player.status.return_value={'status':'Playing','track':{'title':'Test','artist':'Artist'},'position':1,'duration':60}
    app_bus=await MessageBus().connect();tray=Tray(app_bus,player)
    try:
        await tray.update();assert watcher.registrations==['/StatusNotifierItem']
        data=await bus.introspect(tray.bus.unique_name,'/StatusNotifierItem')
        item=bus.get_proxy_object(tray.bus.unique_name,'/StatusNotifierItem',data).get_interface('org.kde.StatusNotifierItem')
        assert await item.get_title()=='> Test — Artist'
        await item.call_activate(0,0);player.desktop_action.assert_called_with('toggle')
        menu_xml=await bus.introspect(tray.bus.unique_name,'/MenuBar')
        menu=bus.get_proxy_object(tray.bus.unique_name,'/MenuBar',menu_xml).get_interface('com.canonical.dbusmenu')
        revision,layout=await menu.call_get_layout(0,-1,[])
        assert revision==1 and len(layout[2])==8
        assert (await menu.call_get_property(2,'label')).value=='Pause'
        await menu.call_event(1,'clicked',Variant('i',0),0);player.desktop_action.assert_called_with('show')
        await menu.call_event(8,'clicked',Variant('i',0),0);player.desktop_action.assert_called_with('stop')
        await tray.update();assert len(watcher.registrations)==1
        await bus.release_name('org.kde.StatusNotifierWatcher');await tray.update()
        await bus.request_name('org.kde.StatusNotifierWatcher');await tray.update()
        assert len(watcher.registrations)==2
        player.settings['tray_enabled']=False;await tray.update();assert not tray.exported
        print('Tray discovery, metadata, menu actions, watcher recovery and disabling passed')
    finally:app_bus.disconnect();bus.disconnect()

asyncio.run(main())
