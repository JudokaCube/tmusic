"""Saved split layouts for terminal panels."""
from copy import deepcopy

PANELS = {
    'songs': 'Songs / current page', 'library': 'Library navigation',
    'lyrics': 'Lyrics', 'visualizer': 'Visualizer', 'track': 'Now playing',
    'progress': 'Progress', 'controls': 'Playback controls',
    'queue': 'Queue', 'downloads': 'Downloads', 'player': 'Player',
}


def split(axis, first, second, ratio=50):
    return {'axis': axis, 'ratio': ratio, 'first': first, 'second': second}


def leaves(tree):
    if not tree: return []
    if isinstance(tree, str): return [tree]
    return leaves(tree['first']) + leaves(tree['second'])


def validate(tree):
    seen=set()
    def visit(node, depth):
        if depth>12: raise ValueError('Layout has too many splits')
        if isinstance(node,str):
            if node not in PANELS or node in seen: raise ValueError('Invalid or duplicate layout panel')
            seen.add(node)
        elif isinstance(node,dict) and set(node)=={'axis','ratio','first','second'}:
            if node['axis'] not in ('horizontal','vertical') or type(node['ratio']) is not int or not 10<=node['ratio']<=90:
                raise ValueError('Invalid layout split')
            visit(node['first'],depth+1);visit(node['second'],depth+1)
        else: raise ValueError('Invalid layout')
    if type(tree) is dict and not tree: return {}
    visit(tree,0)
    return deepcopy(tree)


def remove(tree, panel):
    if not tree or tree==panel: return {}
    if isinstance(tree,str): return tree
    first,second=remove(tree['first'],panel),remove(tree['second'],panel)
    if not first: return second
    if not second: return first
    return split(tree['axis'],first,second,tree['ratio'])


def dock(tree, panel, target, side):
    if panel not in PANELS or side not in ('left','right','above','below'):
        raise ValueError('Invalid docking position')
    if target==panel: return deepcopy(tree)
    tree=remove(tree,panel)
    if not tree: return panel
    axis='horizontal' if side in ('left','right') else 'vertical'
    def attach(node):
        return split(axis,panel,node) if side in ('left','above') else split(axis,node,panel)
    if target is None: return attach(tree)
    if target not in leaves(tree): raise ValueError('Choose an existing destination panel')
    def walk(node):
        if node==target: return attach(node)
        if isinstance(node,str): return node
        return split(node['axis'],walk(node['first']),walk(node['second']),node['ratio'])
    return walk(tree)


def resize(tree, panel, percent):
    """Change the selected panel's share of its closest split."""
    result=deepcopy(tree)
    def walk(node):
        if isinstance(node,str) or not node: return False
        for key in ('first','second'):
            if node[key]==panel:
                node['ratio']=percent if key=='first' else 100-percent
                return True
            if walk(node[key]): return True
        return False
    walk(result)
    return result


def rectangles(tree, y, x, height, width):
    if not tree or height<1 or width<1: return {}
    if isinstance(tree,str): return {tree:(y,x,height,width)}
    horizontal=tree['axis']=='horizontal'
    extent=width if horizontal else height
    gap=1 if extent>=8 else 0
    available=extent-gap
    first=max(1,min(available-1,round(available*tree['ratio']/100))) if available>=2 else available
    second=available-first
    if horizontal:
        a=(y,x,height,first);b=(y,x+first+gap,height,second)
    else:
        a=(y,x,first,width);b=(y+first+gap,x,second,width)
    return rectangles(tree['first'],*a)|rectangles(tree['second'],*b)


def standard(cinema=False, width=110, height=26, lyrics=True, visualizer=False):
    """The same panel tree powers both the default and edited workspaces."""
    content='track' if cinema else 'songs'
    if lyrics: content=split('horizontal' if width>=110 else 'vertical',content,'lyrics',60)
    if visualizer: content=split('vertical',content,'visualizer',75)
    if not cinema and width>=80: content=split('horizontal','library',content,max(10,min(30,round(23/max(1,width-1)*100))))
    return split('vertical',content,'player',max(10,min(90,round((height-6)/max(1,height-1)*100))))


def preset(name):
    if name=='Lyrics above':
        return split('vertical',split('vertical','lyrics','songs',35),'player',80)
    return standard(cinema=name=='Cinema',lyrics=name!='Cinema')
