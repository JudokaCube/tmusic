"""Cached album images rendered with terminal half-block pixels."""
import curses
import hashlib
import io
from pathlib import Path
from urllib.parse import urlparse,unquote
import requests
from PIL import Image,ImageOps
from . import config


def load(url,settings):
    if url.startswith('file://'):
        path=Path(unquote(urlparse(url).path))
        if path.suffix.lower() in ('.mp3','.flac','.m4a','.ogg','.opus'):
            from mutagen import File
            media=File(path)
            pictures=getattr(media,'pictures',[])
            if pictures: data=pictures[0].data
            elif media and media.tags and hasattr(media.tags,'getall') and media.tags.getall('APIC'):
                data=media.tags.getall('APIC')[0].data
            elif media and media.tags and media.tags.get('covr'): data=bytes(media.tags['covr'][0])
            else: raise ValueError('No embedded artwork')
        else: data=path.read_bytes()
    else:
        path=config.CACHE/'art'/(hashlib.sha256(url.encode()).hexdigest()+'.jpg')
        if path.exists(): data=path.read_bytes()
        else:
            if settings['offline']: raise ValueError('Artwork not downloaded')
            with requests.get(url,timeout=8,stream=True) as response:
                response.raise_for_status()
                data=response.raw.read(5_000_001)
            if len(data)>5_000_000: raise ValueError('Artwork too large')
            if settings['cache']:
                path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                path.write_bytes(data)
    image=Image.open(io.BytesIO(data))
    if image.width*image.height>25_000_000: raise ValueError('Artwork too large')
    return image.convert('RGB')


class Painter:
    def __init__(self):
        self.signature=None
        self.cells=[]

    def draw(self,screen,image,y,x,width,height):
        if image is None or min(width,height)<2: return
        rich=curses.has_colors() and curses.COLORS>=256 and curses.COLOR_PAIRS>=512
        basic=curses.has_colors() and curses.COLORS>=8 and curses.COLOR_PAIRS>=160
        if not rich and not basic:
            resized=ImageOps.fit(image.convert('L'),(width,height*2))
            shades=' .:-=+*#%@'
            for row in range(height):
                text=''.join(shades[resized.getpixel((col,row*2))*9//255] for col in range(width))
                try: screen.addstr(y+row,x,text)
                except curses.error: pass
            return
        signature=(id(image),width,height,rich)
        if signature!=self.signature:
            resized=ImageOps.fit(image,(width,height*2))
            pairs={}
            cells=[]
            def color(rgb):
                if not rich: return int(rgb[0]>=128)+2*int(rgb[1]>=128)+4*int(rgb[2]>=128)
                return 16+36*round(rgb[0]/255*5)+6*round(rgb[1]/255*5)+round(rgb[2]/255*5)
            for row in range(height):
                line=[]
                for column in range(width):
                    pair=(color(resized.getpixel((column,row*2))),color(resized.getpixel((column,row*2+1))))
                    if pair not in pairs:
                        number=(256 if rich else 96)+len(pairs)
                        if number>=min(curses.COLOR_PAIRS,32767): number=1
                        else: curses.init_pair(number,*pair)
                        pairs[pair]=number
                    line.append(curses.color_pair(pairs[pair]))
                cells.append(line)
            self.cells=cells
            self.signature=signature
        for row,line in enumerate(self.cells):
            for column,attr in enumerate(line):
                try: screen.addstr(y+row,x+column,'▀',attr)
                except curses.error: pass
