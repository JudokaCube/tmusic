from unittest.mock import Mock,patch

from tmusic import config,settings_catalog
from test_ui_layout import make_ui


def test_catalog_covers_every_preference_once_and_every_tool():
    entries=settings_catalog.entries()
    ids=[key for key,_,_ in entries]
    assert len(ids)==len(set(ids))
    keys={key for key in ids if not key.startswith('@')}
    assert keys | set(settings_catalog.TOOL_KEYS)==set(config.DEFAULTS)-settings_catalog.RETIRED_KEYS
    assert keys.isdisjoint(settings_catalog.TOOL_KEYS)
    assert {key[1:] for key in ids if key.startswith('@')}==set(settings_catalog.ACTIONS)
    assert all('@'+action in ids for action in settings_catalog.TOOL_KEYS.values())
    assert len(settings_catalog.pages())<=9


def test_dashboard_search_and_direct_adjustment():
    from tmusic.settings_dashboard import SettingsDashboard
    ui=make_ui(32,110,'library');ui.running=True;ui.poll=Mock()
    ui.apply_settings=Mock(side_effect=lambda changes:ui.settings.update(changes))
    keys=iter(list('word sync')+['\r','\x1b','\x1b']);ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):ui.settings_menu()
    ui.apply_settings.assert_called_once_with({'word_sync':False})
    desk=SettingsDashboard(ui,query='headphones')
    assert desk.rows()[0][0]=='@audio'
    desk=SettingsDashboard(ui,query='audio_device')
    assert desk.rows()[0][0]=='@audio'
    desk.change('volume',1)
    assert ui.settings['volume'] in config.CHOICES['volume']


def test_dashboard_resizes_and_masks_secrets():
    from tmusic.settings_dashboard import SettingsDashboard
    for h,w in [(1,1),(10,35),(18,50),(24,80),(32,110)]:
        ui=make_ui(h,w,'library')
        ui.settings['oauth_client_secret']='private-value'
        desk=SettingsDashboard(ui,query='oauth')
        with patch('curses.has_colors',return_value=False):desk.draw(desk.rows())
        assert 'private-value' not in str(ui.screen.writes)


def test_dashboard_categories_flatten_subpages():
    from tmusic.settings_dashboard import SettingsDashboard
    ui=make_ui(32,110,'library')
    desk=SettingsDashboard(ui,page='Discord')
    assert desk.rows()
    assert all('Discord' in path for _,path,_ in desk.rows())
    desk.scope=None;desk.category=desk.categories.index('Accounts & integrations')
    assert 'oauth_client_secret' in {key for key,_,_ in desk.rows()}


def test_audio_picker_handles_empty_devices_and_selects_current():
    ui=make_ui(32,110,'library');ui.message=Mock();ui.apply_settings=Mock()
    ui.player.engine.command.return_value=[]
    ui.settings_action('audio')
    ui.message.assert_called_once();ui.apply_settings.assert_not_called()
    ui.settings['audio_device']='headphones'
    ui.player.engine.command.return_value=[{'name':'auto','description':'Default'},{'name':'headphones','description':'Headphones'}]
    ui.menu=Mock(return_value=0)
    ui.edit_value('audio_device',1)
    assert ui.menu.call_args.args[2]==1
    ui.apply_settings.assert_called_once_with({'audio_device':'auto'})


def test_account_shortcut_opens_central_settings_page():
    ui=make_ui(32,110,'library');ui.settings_page=Mock()
    ui.accounts()
    ui.settings_page.assert_called_once_with('Accounts & integrations')


def test_setup_failure_stays_in_settings_and_reports_error():
    ui=make_ui(32,110,'library');ui.accounts=Mock(side_effect=ValueError('Connect Last.fm first'));ui.message=Mock()
    ui.settings_action('lastfm_finish')
    ui.message.assert_called_once_with('Could not complete setup','Connect Last.fm first')


def test_configuration_has_one_home_and_advanced_pages_stay_nested():
    ui=make_ui(32,110,'library')
    assert not {'View & layout','Playback options','Updates','Account & integrations'} & set(ui.SECTIONS)
    assert settings_catalog.find('Advanced Google login').actions==['oauth']
    assert settings_catalog.find('Discord').pages
    assert settings_catalog.find('Visible panels').keys==['inline_lyrics','cinema_lyrics','cinema_visualizer']


def test_dashboard_category_navigation_and_inline_choices():
    import curses
    ui=make_ui(32,110,'library');ui.running=True;ui.poll=Mock()
    ui.apply_settings=Mock(side_effect=lambda changes:ui.settings.update(changes))
    keys=iter(['\t',curses.KEY_DOWN,'\r',curses.KEY_DOWN,curses.KEY_RIGHT,'\x1b'])
    ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):ui.settings_menu()
    assert ui.apply_settings.call_args.args[0]['volume'] in config.CHOICES['volume']


def test_changed_settings_include_layout_tools():
    from tmusic.settings_dashboard import SettingsDashboard
    ui=make_ui(32,110,'library');ui.settings['dock_browse']={'custom':True}
    desk=SettingsDashboard(ui);desk.category=len(desk.categories)-1
    assert '@layouts' in {key for key,_,_ in desk.rows()}
