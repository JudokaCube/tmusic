"""Text templates and public links for Discord presence."""
from urllib.parse import quote, urlsplit

PLACEHOLDERS=('title','artist','album','status','view','queue_length','queue_remaining','session_minutes','elapsed','duration','track_url')


def fields(status,settings,idle=False):
    item={} if idle else status.get('track') or {}
    def stamp(value):
        value=max(0,int(value or 0));return f'{value//60}:{value%60:02}'
    return dict(title=item.get('title',''),artist=item.get('artist','') if settings['discord_artist'] else '',
                album=item.get('album','') if settings['discord_album'] else '',status=status.get('status','Idle'),
                view='Offline music' if settings['offline'] else status.get('view','Browse'),
                queue_length=str(status.get('queue_length',0)),
                queue_remaining=str(max(0,status.get('queue_length',0)-max(0,status.get('index',-1)+1))),
                session_minutes=str(int(status.get('session_seconds',0)//60)),
                elapsed=stamp(0 if idle else status.get('position',0)),duration=stamp(0 if idle else status.get('duration',0)),
                track_url='https://music.youtube.com/watch?v='+quote(item['id'],safe='') if item.get('id') and not item.get('path') else '')


def expand(template,values,limit=128):
    for key,value in values.items(): template=template.replace('{'+key+'}',str(value))
    return template.strip()[:limit]


def valid_url(url):
    try:
        parsed=urlsplit(url)
        return (parsed.scheme in ('https','http') and bool(parsed.hostname) and not parsed.username and not parsed.password
                and len(url)<=512 and not any(c.isspace() or ord(c)<32 for c in url) and '{' not in url and '}' not in url)
    except ValueError: return False


def button_url(template,values):
    if template=='{track_url}': return values['track_url']
    for key,value in values.items():
        if '{'+key+'}' in template and not value: return ''
        template=template.replace('{'+key+'}',quote(str(value),safe=''))
    return template if valid_url(template) else ''


def buttons(settings,values,idle=False):
    result=[]
    if not idle or settings['discord_buttons_idle']:
        for number in (1,2):
            label=expand(settings[f'discord_button{number}_label'],values,32)
            url=button_url(settings[f'discord_button{number}_url'],values)
            if label and url and valid_url(url): result.append({'label':label,'url':url})
    if not idle and settings['discord_link'] and values['track_url'] and len(result)<2:
        if not any(button['url']==values['track_url'] for button in result):
            result.append({'label':'Listen on YouTube Music','url':values['track_url']})
    return result
