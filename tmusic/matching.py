"""Conservative matching of music metadata to lyric catalogue records."""
import re
import unicodedata
from difflib import SequenceMatcher


def clean_title(value):
    value = re.sub(r'\s*[\[(](?:official\b[^\])]*|lyrics?|audio|visuali[sz]er|music video|hd|4k)[\])]','',value,flags=re.I)
    return re.sub(r'\s*[-–—|]\s*(?:official (?:audio|video)|lyrics?|audio)$','',value,flags=re.I).strip()


def primary_artist(value):
    value = re.split(r', | feat\.? | ft\.? | & | featuring ',value,flags=re.I)[0]
    return re.sub(r'\s*-\s*Topic$','',value,flags=re.I).strip()


def normalized(value):
    value = unicodedata.normalize('NFKD',value).casefold()
    return ' '.join(re.findall(r'[^\W_]+',value,flags=re.U))


def best_match(records,title,artist,duration=0):
    title,artist = normalized(clean_title(title)),normalized(primary_artist(artist))
    ranked=[]
    for record in records:
        if not isinstance(record,dict): continue
        if not any(record.get(k) for k in ('syncedLyrics','plainLyrics','lyricsfile','instrumental')): continue
        name = normalized(clean_title(record.get('trackName','')))
        who = normalized(primary_artist(record.get('artistName','')))
        title_score=SequenceMatcher(None,title,name).ratio()
        artist_score=SequenceMatcher(None,artist,who).ratio()
        if title_score<.82 or (artist and artist_score<.65): continue
        length=record.get('duration') or 0
        if not isinstance(length,(int,float)): continue
        delta=abs(length-duration) if length and duration else 0
        if duration and length and delta>max(10,duration*.06): continue
        # Do not replace a studio version with a live/remix version.
        variants=('live','remix','instrumental','karaoke','acoustic','sped up','slowed')
        if any((word in title)!=(word in name) for word in variants): continue
        score=title_score*.65+artist_score*.3+(.05 if record.get('syncedLyrics') else 0)-min(.1,delta/200)
        ranked.append((score,record))
    return max(ranked,key=lambda pair:pair[0])[1] if ranked else None
