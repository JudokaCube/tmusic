"""Named layout snapshots; no account or playback settings."""
from copy import deepcopy
from . import docking

KEYS=('app_layout','dock_browse','dock_cinema','inline_lyrics','visualizer','cinema_lyrics','cinema_visualizer')


def capture(settings):
    return {key:deepcopy(settings[key]) for key in KEYS}


def validate(profiles):
    if not isinstance(profiles,dict) or len(profiles)>30:
        raise ValueError('Keep at most 30 layout profiles')
    for name,profile in profiles.items():
        if not isinstance(name,str) or not name.strip() or len(name)>40 or any(ord(c)<32 for c in name):
            raise ValueError('Profile names need 1–40 printable characters')
        if not isinstance(profile,dict) or set(profile)!=set(KEYS): raise ValueError('Invalid layout profile')
        if profile['app_layout'] not in ('library','cinema'): raise ValueError('Invalid profile view')
        for key in ('dock_browse','dock_cinema'): docking.validate(profile[key])
        for key in KEYS[3:]:
            if type(profile[key]) is not bool: raise ValueError('Invalid profile panel option')
    return deepcopy(profiles)
