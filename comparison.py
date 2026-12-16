"""Compare source data independently of edited drilling and production records."""
import hashlib
import json
import re
from collections import defaultdict
from copy import deepcopy
from dataclasses import replace
from board import gerber
import cam

NAMES={'GTL':'Медь • верх','GBL':'Медь • низ','DRL':'Сверловка','GKO':'Контур',
       'GTS':'Маска • верх','GBS':'Маска • низ','GTO':'Шелкография • верх',
       'GBO':'Шелкография • низ','PIN':'Контакты и цепи','PART':'Компоненты'}


def location(h):
    return tuple(sorted((h.start,h.end))) if h.end else (h.start,)


SIGNATURE_VERSION='ap1:'
_DEFINITION=re.compile(r'%ADD(\d+)(C|O|R|RoundRect),([^*]+)\*%')
_SELECT=re.compile(r'(?:G54)?D(\d+)\*')


def layer_commands(text):
    """Resolve EasyEDA D-codes at the point of use, retaining draw order and polarity."""
    apertures={}
    selected=emitted=None
    region=False
    for raw in text.splitlines():
        line=raw.strip()
        if not line or line.startswith('G04'):continue
        definition=_DEFINITION.fullmatch(line)
        if definition:
            code,shape,params=definition.groups()
            values=[v.rstrip('0').rstrip('.') if '.' in v else v for v in params.split('X')]
            apertures[code]=shape+','+'X'.join(values)
            continue
        select=_SELECT.fullmatch(line)
        if select and select[1] in apertures:
            selected=apertures[select[1]]
            continue
        if line=='G36*':region=True
        if line=='G37*':region=False
        if not region and line.endswith(('D01*','D03*')) and selected!=emitted:
            yield '@'+selected
            emitted=selected
        yield line


def features(p):
    data={key:'\n'.join(layer_commands(layer)) for key,layer in p.layers.items()}
    data['DRL']=sorted((location(h),h.kind,h.original or h.diameter,h.diameter) for h in p.initial)
    if p.connectivity:data['PIN']=sorted(
        tuple(vars(pin).values()) for pin in p.connectivity.pins)
    if p.components or p.bom_rows:
        import bom
        data['PART']=dict(p.components)
        for ref in p.raw_parts.keys()|p.bom_rows.keys():
            raw=p.raw_parts.get(ref,{})
            if ref in p.bom_rows or 'include' in raw:
                item=bom.part(raw,p.bom_rows.get(ref))
                data['PART'][ref]={**p.components.get(ref,{}),**{k:v for k,v in item.items() if k!='extra'}}
    return data


def signature(p):
    raw=json.dumps([p.bounds,features(p)],sort_keys=True,separators=(',',':'))
    return SIGNATURE_VERSION+hashlib.sha256(raw.encode()).hexdigest()


def layers(p):
    data={key:gerber(text) for key,text in p.layers.items()}
    data['DRL']=[(cam.segment(h.start,h.end),h.original or h.diameter,False,False) if h.end
                 else (cam.circle(h.start,h.original or h.diameter),0,True,False) for h in p.initial]
    if p.connectivity:data['PIN']=[(pin.footprint(),0,True,False) for pin in p.connectivity.pins]
    if p.components or p.bom_rows:data['PART']=data.get('PIN',[])
    return data


def hole_map(before,after):
    a,b=defaultdict(list),defaultdict(list)
    for i,h in enumerate(before.initial):a[location(h)].append(i)
    for i,h in enumerate(after.initial):b[location(h)].append(i)
    return {ids[0]:b[key][0] for key,ids in a.items() if len(ids)==len(b[key])==1}


def differences(before,after):
    mapping=hole_map(before,after)
    mapped=set(mapping.values())
    for i,h in enumerate(before.initial):
        if i not in mapping:yield 'DRL',h.center,'−  Отверстие или паз'
        else:
            other=after.initial[mapping[i]]
            if (h.original,h.kind)!=(other.original,other.kind):
                yield 'DRL',h.center,f'Ø {h.original or h.diameter:g} → {other.original or other.diameter:g}  {h.kind} → {other.kind}'
    for i,h in enumerate(after.initial):
        if i not in mapped:yield 'DRL',h.center,'+  Отверстие или паз'
    anchors={pin.ref:(pin.x,pin.y) for p in (before,after) if p.connectivity for pin in p.connectivity.pins}
    parts_a,parts_b=features(before).get('PART',{}),features(after).get('PART',{})
    for ref in sorted(parts_a.keys()|parts_b.keys()):
        old,new=parts_a.get(ref),parts_b.get(ref)
        if old==new:continue
        if not old:msg='+  '+ref
        elif not new:msg='−  '+ref
        else:
            changes=[f"{old.get(k) or '—'} → {new.get(k) or '—'}" for k in ('value','name') if old.get(k)!=new.get(k)]
            if any(old.get(k)!=new.get(k) for k in ('x','y','layer','rotation')):changes.append('положение')
            if any(old.get(k)!=new.get(k) for k in old.keys()|new.keys() if k not in ('x','y','layer','rotation','value','name')):
                changes.append('BOM')
            msg=ref+'   '+', '.join(changes)
        yield 'PART',anchors.get(ref),msg
    def pins(p):
        return {pin.name:pin for pin in p.connectivity.pins} if p.connectivity else {}
    first,second=pins(before),pins(after)
    for name in sorted(first.keys()|second.keys()):
        old,new=first.get(name),second.get(name)
        if old==new:continue
        pin=new or old
        if not old:msg='+  '+name
        elif not new:msg='−  '+name
        elif old.net!=new.net:msg=f'{name}   {old.net} → {new.net}'
        else:msg='↔  '+name
        yield 'PIN',(pin.x,pin.y),msg


def transfer(old,new,geometry):
    """Only carry unambiguous exact matches. Report every omitted override."""
    issues=[]
    if old.job.get('panel'):issues.append('Создайте панель для новой ревизии и проверьте реперы.')
    if old.job.get('bom_override'):issues.append('Ручная BOM относится к старой ревизии. Для новой используется BOM из ZIP.')
    new.stock=old.stock
    new.overlap=old.overlap
    new.job.update(deepcopy({k:v for k,v in old.job.items() if k not in
                            ('panel','mounted','bom_override','serial','legacy','batch','date','stages','refs','marks','rev','preview')}))
    new.job.update(preview=old.next_number,rev=old.current+1)
    if old.bounds!=new.bounds:issues.append('Габариты изменены. Проверьте начало координат и заготовку.')
    try:cam.require_stock(new)
    except ValueError as e:issues.append(str(e))
    mapping=hole_map(old,new)
    matched={}
    for i,h in enumerate(old.initial):
        j=mapping.get(i)
        if j is not None and (new.initial[j].kind,new.initial[j].original)==(h.kind,h.original):
            matched[i]=j
            if h!=old.holes[i]:
                new.holes[j]=replace(new.holes[j],enabled=old.holes[i].enabled,diameter=old.holes[i].diameter)
        elif h!=old.holes[i]:issues.append(f'№{i+1}   Правка сверловки не перенесена')
    if old.origin is not None:
        new.origin=matched.get(old.origin)
        if new.origin is None:issues.append('Ноль XY сброшен. Исходное отверстие изменено или удалено.')
    blocked=None
    for n,(x,y,i) in enumerate(old.job['refs'],1):
        try:
            if i is not None and i not in matched:raise ValueError('нет совпадения')
            if i is None and blocked is None:
                blocked=list(cam.keepouts(new,geometry,new.job['drill'],new.job['clearance']))
            new.job['refs'].append([x,y,matched.get(i)])
            try:cam.check_refs(new,blocked)
            except ValueError:
                new.job['refs'].pop()
                raise
        except ValueError as e:issues.append(f'Репер {n} пропущен. {e}')
    for mark in old.job['marks']:
        try:
            area=cam.mark_path(new.job,mark)
            if not cam.outline(geometry).contains(area):raise ValueError('за контуром')
            windows=cam.artwork(new,geometry,mark[0],'S')
            if any(not clear and path.intersects(area) for path,clear in cam.shapes(windows)):
                raise ValueError('пересечение с окном маски')
            new.job['marks'].append(deepcopy(mark))
        except ValueError as e:issues.append(f'Надпись «{mark[3]}» пропущена. {e}')
    new.validate()
    return issues
