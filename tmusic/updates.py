"""Check the official GitHub repository and update a virtualenv installation."""
import re
import subprocess
import sys
import time

import requests
from . import __version__, config

REPOSITORY='JudokaCube/tmusic'


def version_tuple(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+\.\d+\.\d+',value):
        raise ValueError('GitHub returned an invalid version')
    return tuple(map(int,value.split('.')))


def check(force=False):
    cache=config.read_json(config.CACHE/'update.json',{})
    if not force and isinstance(cache,dict):
        try:
            version_tuple(cache.get('version'))
            if re.fullmatch('[0-9a-f]{40}',cache.get('sha','')) and 0<=time.time()-cache.get('checked',0)<86400:
                return cache
        except (ValueError,TypeError): pass
    response=requests.get(f'https://api.github.com/repos/{REPOSITORY}/commits/main',timeout=15,
                          headers={'Accept':'application/vnd.github+json','User-Agent':'tmusic/'+__version__})
    response.raise_for_status()
    sha=response.json().get('sha','')
    if not re.fullmatch('[0-9a-f]{40}',sha): raise ValueError('GitHub returned an invalid commit')
    response=requests.get(f'https://raw.githubusercontent.com/{REPOSITORY}/{sha}/tmusic/__init__.py',timeout=15)
    response.raise_for_status()
    match=re.search(r'^__version__\s*=\s*[\"\'](\d+\.\d+\.\d+)[\"\']',response.text,re.M)
    if not match: raise ValueError('Could not read the GitHub version')
    result={'version':match[1],'sha':sha,'checked':time.time()}
    version_tuple(result['version'])
    config.write_json(config.CACHE/'update.json',result)
    return result


def available(info):
    return bool(info and version_tuple(info.get('version'))>version_tuple(__version__))


def install(info):
    if sys.prefix==sys.base_prefix:
        raise ValueError('In-app updates need the virtual environment created by sh install.sh')
    sha=info.get('sha','')
    if not re.fullmatch('[0-9a-f]{40}',sha) or not available(info):
        raise ValueError('Check for a newer version before updating')
    url=f'https://github.com/{REPOSITORY}/archive/{sha}.zip'
    result=subprocess.run([sys.executable,'-m','pip','install','--upgrade','--disable-pip-version-check',
                           '--timeout','20','--retries','2',url],capture_output=True,text=True,timeout=300)
    if result.returncode:
        raise ValueError('Update failed. Check your connection and free disk space, then retry.')
    return 'Installed tmusic '+info['version']+'. Restart tmusic to use the update.'
