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


def test_typing_in_settings_home_starts_global_search():
    ui=make_ui(32,110,'library');ui.running=True;ui.draw=Mock()
    ui.settings_search=Mock()
    keys=iter(['v','\x1b']);ui.key=lambda:next(keys)
    with patch('curses.has_colors',return_value=False):ui.settings_menu()
    ui.settings_search.assert_called_once_with('v')


def test_search_keeps_query_and_opens_same_audio_picker():
    ui=make_ui(32,110,'library');ui.running=True
    ui.settings_action=Mock()
    calls=[]
    def menu(title,values,index=0,**kwargs):
        calls.append(kwargs)
        assert kwargs['query_state']==['headphones']
        if len(calls)==1:
            index=next(i for i,s in enumerate(values) if s.startswith('Choose audio output'))
            assert 'headphones' in kwargs['search_terms'][index]
            assert 'audio_device' in kwargs['search_terms'][index]
            return index
        return None
    ui.menu=menu
    ui.settings_search('headphones')
    ui.settings_action.assert_called_once_with('audio')
    assert len(calls)==2


def test_search_does_not_expose_secrets():
    ui=make_ui(32,110,'library');ui.running=True
    ui.settings['oauth_client_secret']='private-value'
    def menu(title,values,**kwargs):
        assert 'private-value' not in str(values)+str(kwargs.get('search_terms'))
        return None
    ui.menu=lambda title,values,index=0,**kwargs:menu(title,values,**kwargs)
    ui.settings_search()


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
