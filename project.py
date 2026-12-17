"""Portable workshop project, metric EasyEDA Excellon and drilling jobs."""
import io
import storage
import bom
import csv
import json
import math
import re
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path

STEPS = ['Печать фотошаблонов', 'Перенос тонера', 'Травление', 'Паяльная маска',
         'Сверление и пазы', 'Контроль совмещения', 'Шелкография',
         'Лужение и перемычки', 'Прозвонка', 'Монтаж']
OPTIONAL_STEPS = {3:'mask',6:'silk'}
# Old projects stored parallel lists of completion flags and journal entries.
LEGACY_ORDER = (0,1,2,5,3,4,None,6,7,8)
KINDS = {'via': 'Переходы', 'round': 'Отверстия', 'npth': 'Без металлизации', 'slot': 'Пазы'}
MAX_BYTES = 64_000_000


@dataclass(frozen=True)
class Hole:
    start: tuple
    diameter: float
    end: tuple = None
    kind: str = 'round'
    original: float = None
    enabled: bool = True

    @property
    def center(self):
        return tuple((a+b)/2 for a,b in zip(self.start,self.end)) if self.end else self.start

    def points(self, overlap):
        if not self.end:
            return [self.start]
        n = math.ceil(math.dist(self.start,self.end)/(self.diameter*(1-overlap/100))-1e-10)
        if not 1 <= n <= 5000:
            raise ValueError('Некорректная длина паза или шаг')
        return [tuple(round(a+(b-a)*i/n,5) for a,b in zip(self.start,self.end)) for i in range(n+1)]


def parse_drl(data, name=''):
    text = data.decode('utf-8-sig').upper()
    kind = 'npth' if 'NON_PLATED' in text or 'NPTH' in name.upper() else 'round'
    if 'THROUGH_VIA' in name.upper() or 'PTH_THROUGH_VIA' in text:
        kind = 'via'
    tools, holes = {}, []
    metric = cutting = False
    diameter = pos = None

    def point(token):
        m = re.fullmatch(r'X([+-]?\d+\.\d*)Y([+-]?\d+\.\d*)',token)
        if not m:
            raise ValueError('Нужны абсолютные координаты X и Y с десятичной точкой. '+token[:60])
        return tuple(map(float,m.groups()))

    for raw in text.splitlines():
        line = ''.join(raw.split(';')[0].split())
        if line in ('','M48','M95','M30','%','G90','G05','FMAT,2','T0','T00'):
            continue
        if line.split(',')[0] in ('METRIC','M71'):
            metric=True
            continue
        m=re.fullmatch(r'T(\d+)(?:C(\d*\.?\d+))?',line)
        if m:
            tool=int(m[1])
            if m[2]:
                tools[tool]=float(m[2])
            diameter=tools.get(tool)
            continue
        if not metric or not diameter:
            raise ValueError('Проверьте единицы METRIC и таблицу инструментов. '+line[:50])
        if line.startswith('G00X'):
            pos=point(line[3:])
        elif line=='M15' and pos:
            cutting=True
        elif line=='M16':
            cutting=False
            pos=None
        elif cutting and line.startswith('G01X'):
            target=point(line[3:])
            holes.append(Hole(pos,diameter,target,'slot',diameter))
            pos=target
        elif not cutting:
            pair=line.split('G85')
            if len(pair)>2:
                raise ValueError('Неверный G85')
            end=point(pair[1]) if len(pair)==2 else None
            holes.append(Hole(point(pair[0]),diameter,end,'slot' if end else kind,diameter))
        else:
            raise ValueError('Неизвестная команда фрезерования '+line[:40])
    if cutting:
        raise ValueError('Незавершённый паз')
    return holes


def contour_slots(text):
    """Recognize closed internal EasyEDA capsules, without drilling arbitrary outlines."""
    if '%FSLAX45Y45*%' not in text or '%MOMM*%' not in text:
        return
    paths=[]
    for line in text.splitlines():
        m=re.fullmatch(r'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([12])\*',line.strip())
        if not m:
            continue
        if m[6]=='2':
            paths.append([])
        if paths:
            paths[-1].append((m[1],(int(m[2])/1e5,int(m[3])/1e5),
                              (int(m[4] or 0)/1e5,int(m[5] or 0)/1e5)))
    if len(paths)<2:
        return
    xs,ys=zip(*(p for path in paths for _,p,_ in path))
    for path in paths:
        if len(path)!=5 or math.dist(path[0][1],path[-1][1])>.001:
            continue
        arcs=[]
        for i in range(1,5):
            mode,pt,(u,v)=path[i]
            if mode=='1':
                continue
            x,y=path[i-1][1]
            c=(round(x+u,5),round(y+v,5))
            radius=math.hypot(u,v)
            if math.dist((x+2*u,y+2*v),pt)>.001 or not radius:
                break
            if min(c[0]-min(xs),max(xs)-c[0],c[1]-min(ys),max(ys)-c[1])<=radius+.001:
                break
            arcs.append((i,mode,c,radius))
        else:
            if len(arcs)==2:
                (i,mode,a,ra),(j,mode2,b,rb)=arcs
                if j-i==2 and mode==mode2 and abs(ra-rb)<.001 and math.dist(a,b)>.001:
                    d=round(2*ra,5)
                    yield Hole(a,d,b,'slot',d)


def merge_tools(holes):
    sizes=sorted({h.diameter for h in holes})
    tools={}
    i=0
    while i<len(sizes):
        j=i
        while j+1<len(sizes) and round(sizes[j+1]-sizes[i],5)<=.02:
            j+=1
        d=sizes[j]
        if round(abs(d-round(d,2)),5)<=.001:
            d=round(d,2)
        for size in sizes[i:j+1]:
            tools[size]=d
        i=j+1
    return [replace(h,diameter=tools[h.diameter]) for h in holes]


def unpack(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(f.file_size for f in z.infolist())>MAX_BYTES or len(z.infolist())>2000:
            raise ValueError('Слишком большой архив')
        return {f.filename:z.read(f) for f in z.infolist() if not f.is_dir()}


def point_json(p):
    return float(p['x']), float(p['y'])


def check_point(p):
    if len(p)!=2 or not all(math.isfinite(x) and abs(x)<100000 for x in p):
        raise ValueError('Недопустимая координата')


class Project:
    def __init__(self,path,stock=(100,50),revision=None,run=None,draft=None):
        path=Path(path)
        self.path=self.token=self.run=None
        self.identity=()
        self.status=self.reason=''
        self.current=self.revision=self.next_number=1
        self.source=path.name
        dbname=state=None
        with path.open('rb') as f:header=f.read(16)
        if header==storage.MAGIC:
            dbname,state=storage.read(self,path,revision,run)
            if draft:state=json.loads(draft)
        else:
            if path.stat().st_size>MAX_BYTES:raise ValueError('Файл больше 64 МБ')
            self.data=path.read_bytes()
        files=unpack(self.data) if self.data.startswith(b'PK') else {}
        if not self.token and 'workshop.json' in files:
            state=json.loads(files['workshop.json'])
            if state['version']!=1:
                raise ValueError('Другая версия проекта')
            self.path=path
            self.data=files['source']
            self.source=state['source']
            files=unpack(self.data) if self.data.startswith(b'PK') else {}
        self.components={}
        self.raw_parts={}
        self.bom_rows={}
        self.bom_error=''
        if 'BOM.csv' in files:
            try:self.bom_rows=bom.read_csv(files['BOM.csv'])
            except (ValueError,csv.Error) as e:self.bom_error=str(e)
        if 'manifest.json' in files:
            manifest=json.loads(files['manifest.json'])
            if manifest.get('format')=='pcb-workshop':
                key=(manifest.get('projectUuid'),manifest.get('pcbUuid'))
                if manifest.get('version')!=1 or not all(isinstance(k,str) and k.strip() for k in key):
                    raise ValueError('Некорректный manifest.json')
                if not self.token:self.identity=key
                if 'components.json' in files:
                    for part in json.loads(files['components.json']):
                        if not isinstance(part.get('ref'),str):raise ValueError('Некорректный компонент')
                        self.raw_parts[part['ref']]=part
                        self.components[part['ref']]={k:part.get(k) for k in ('name','value','x','y','rotation','layer')}
        self.name=dbname or re.sub(r'(-LUT|-CAM)$','',Path(self.source).stem,flags=re.I)
        self.files={Path(k).name:v for k,v in files.items() if k.lower().endswith(('.pdf','.zip','.drl','.json','.csv'))}
        nested=self.files.get('Gerber-CAM-open-vias.zip') or self.files.get('Gerber-EasyEDA-original.zip')
        ger=unpack(nested) if nested else files
        if not nested and any(k.upper().endswith('.GTL') for k in files):
            self.files['Gerber.zip']=self.data
        self.connectivity=None
        self.probe_error=''
        probe=next((v for k,v in ger.items() if Path(k).name.casefold()=='flyingprobetesting.json'),None)
        if probe:
            from connectivity import Connectivity
            try:
                self.connectivity=Connectivity(probe)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as e:
                self.probe_error='Ошибка FlyingProbeTesting.json — '+str(e)
        self.placement={}
        if probe:
            from connectivity import rows
            try:
                self.placement={str(c['COMPONENT_NAME']):c for c in rows(json.loads(probe)['components'])
                                if not re.fullmatch(r'PAD\d+',str(c['COMPONENT_NAME']),re.I)}
            except (ValueError,TypeError,KeyError,AttributeError):pass
        self.layers={}
        for k,v in ger.items():
            ext=Path(k).suffix.upper()[1:]
            if ext in ('GTL','GBL','GTS','GBS','GKO','GTO','GBO'):
                if ext in self.layers:
                    raise ValueError('Откройте архив одной платы')
                self.layers[ext]=v.decode('utf-8-sig')
        meta=self.files.get('holes.json')
        if self.source.lower().endswith('.json'):
            meta=self.data
        self.bounds=None
        if meta:
            doc=json.loads(meta)
            if doc['unit']!='mm':
                raise ValueError('Нужен holes.json в миллиметрах')
            self.holes=[]
            for h in doc['holes']:
                d=float(h['diameter'])
                end=point_json(h['end']) if h.get('end') else None
                kind='slot' if end else 'npth' if h.get('plated') is False else 'round'
                self.holes.append(Hole(point_json(h['start']),d,end,kind,float(h.get('originalDiameter',d))))
            if doc.get('bounds'):
                self.bounds=tuple(float(doc['bounds'][k]) for k in ('left','bottom','right','top'))
        elif files:
            unique={}
            for name,data in ger.items():
                if name.lower().endswith(('.drl','.xln','.exc')):
                    for h in parse_drl(data,name):
                        key=h.start,h.end,h.diameter
                        if key not in unique or h.kind=='via':
                            unique[key]=h
            for slot in contour_slots(self.layers.get('GKO','')):
                if not any(h.end and abs(h.diameter-slot.diameter)<.001 and
                           min(max(math.dist(h.start,a),math.dist(h.end,b)) for a,b in
                               [(slot.start,slot.end),(slot.end,slot.start)])<.001 for h in unique.values()):
                    unique[slot.start,slot.end,slot.diameter]=slot
            self.holes=merge_tools(list(unique.values()))
        else:
            self.holes=merge_tools(parse_drl(self.data,self.source))
        if not 1<=len(self.holes)<=10000:
            raise ValueError('Нужно от 1 до 10 000 объектов сверловки')
        vias=set()
        for name,data in ger.items():
            if name.upper().endswith('THROUGH_VIA.DRL'):
                vias.update(h.start for h in parse_drl(data,name))
        self.holes=[replace(h,kind='via') if h.start in vias and not h.end else h for h in self.holes]
        for h in self.holes:
            check_point(h.start)
            if h.end:
                check_point(h.end)
        self.estimated=False
        if not self.bounds:
            xy=[p for h in self.holes for p in (h.start,h.end) if p]
            margin=max(h.diameter for h in self.holes)/2+2
            if 'GKO' in self.layers and '%FSLAX45Y45*%' in self.layers['GKO']:
                edge=[(int(x)/1e5,int(y)/1e5) for x,y in re.findall(r'X(-?\d+)Y(-?\d+)',self.layers['GKO'])]
                if edge:
                    xy,margin=edge,0
            self.estimated=True
            xs,ys=zip(*xy)
            self.bounds=min(xs)-margin,min(ys)-margin,max(xs)+margin,max(ys)+margin
        l,b,r,t=self.bounds
        check_point((l,b))
        check_point((r,t))
        if not (l<r and b<t):
            raise ValueError('Проверьте размеры платы')
        self.initial=self.holes.copy()
        self.overlap=50
        self.done=[False]*len(STEPS)
        self.notes=''
        self.stock=tuple(stock)
        self.origin=None
        self.soldered=frozenset()
        self.job=dict(mounted=[],bom_override={},serial=0,marks=[],refs=[],mask='#11624c',silk='#f4f6e8',
                      skipped=[],stages=[['',''] for _ in STEPS],drill=.8,clearance=.4)
        self.inner=any(re.search(r'\.(G[0-9]+|GL[0-9]+|GP[0-9]+)$',k.upper()) for k in ger)
        if state:
            self.job.update(state.get('job',{}))
            if not self.token and self.job['serial']:self.job['legacy']=True
            self.stock=tuple(state.get('stock',stock))
            self.origin=state.get('origin')
            self.soldered=frozenset(state.get('soldered',[]))
            self.overlap=state['overlap']
            self.done=state['done']
            if len(self.done)==9:
                logs=state.get('job',{}).get('stages',[['',''] for _ in self.done])
                if len(logs)!=9:raise ValueError('Повреждён журнал производства')
                if any(self.done[6:]):self.job['skipped']=['silk']
                self.done=[False if i is None else self.done[i] for i in LEGACY_ORDER]
                self.job['stages']=[['',''] if i is None else logs[i] for i in LEGACY_ORDER]
            self.notes=state['notes']
            if not all(type(v)==bool for v in self.done) or len(state['changes'])!=len(self.holes) or len(self.done)!=len(STEPS) or not isinstance(self.notes,str):
                raise ValueError('Повреждены данные проекта')
            self.holes=[replace(h,diameter=float(d),enabled=bool(e)) for h,(d,e) in zip(self.holes,state['changes'])]
        if draft:self.name=self.job.get('project',self.name)
        self.job.update(project=self.name,rev=self.revision,preview=self.next_number)
        self.validate()

    def component_side(self,ref):
        layer=self.raw_parts.get(ref,{}).get('layer')
        if layer in (1,2):return 'T' if layer==1 else 'B'
        side=str(self.placement.get(ref,{}).get('LAYER','')).upper()
        if side in ('T','B'):return side
        return ''

    def assembly_parts(self):
        rows=self.job['bom_override'] or self.bom_rows
        refs=set(self.raw_parts)|set(rows)
        if not self.raw_parts:refs.update(self.placement)
        return {ref:bom.part(self.raw_parts.get(ref,{}),rows.get(ref)) for ref in refs}

    @property
    def output_name(self):
        if not self.token:return self.name
        suffix=f'{self.run:04}' if self.run else 'preview'
        return f'{self.name}-R{self.revision:02}-{suffix}'

    @property
    def zero(self):
        return (0.,0.) if self.origin is None else self.holes[self.origin].center

    def local(self,point):
        return tuple(round(a-b,6) for a,b in zip(point,self.zero))

    def g92(self,i):
        x,y=self.local(self.holes[i].center)
        return f'G92 X{x:.6f} Y{y:.6f}'

    def validate(self):
        j=self.job
        skipped=j['skipped']
        if (not isinstance(skipped,list) or any(k not in OPTIONAL_STEPS.values() for k in skipped)
                or len(set(skipped))!=len(skipped) or len(self.done)!=len(STEPS)
                or any(self.done[i] and k in skipped for i,k in OPTIONAL_STEPS.items())):
            raise ValueError('Повреждена маршрутная карта')
        if (not isinstance(j['mounted'],list) or not all(isinstance(s,str) for s in j['mounted'])
                or not isinstance(j['bom_override'],dict)
                or not all(isinstance(r,dict) for r in j['bom_override'].values())):
            raise ValueError('Повреждены данные монтажа')
        if not (type(j['serial']) is int and 0<=j['serial']<10**15 and
                .1<=j['drill']<=10 and .05<=j['clearance']<=10 and
                all(re.fullmatch('#[0-9a-fA-F]{6}',j[c]) for c in ('mask','silk')) and
                len(j['stages'])==len(STEPS) and all(len(row)==2 and all(isinstance(s,str) for s in row) for row in j['stages'])):
            raise ValueError('Повреждены данные производства')
        for x,y,i in j['refs']:
            check_point((x,y))
            if i is not None and (type(i)!=int or not 0<=i<len(self.holes) or self.holes[i].end or self.holes[i].center!=(x,y)):
                raise ValueError('Не найден репер')
        for side,x,y,text,height in j['marks']:
            check_point((x,y))
            if side not in ('T','B') or not isinstance(text,str) or not text.strip() or len(text)>80 or not .3<=height<=20:
                raise ValueError('Проверьте маркировку')
        if len(self.stock)!=2 or not all(1<=n<=3000 for n in self.stock):
            raise ValueError('Размеры заготовки должны быть от 1 до 3000 мм')
        if self.origin is not None and (type(self.origin)!=int or not 0<=self.origin<len(self.holes)):
            raise ValueError('Не найдено отверстие начала координат')
        if any(type(i)!=int or not 0<=i<len(self.holes) or self.holes[i].kind!='via' for i in self.soldered):
            raise ValueError('Повреждены отметки пайки')
        if type(self.overlap)!=int or not 10<=self.overlap<=85:
            raise ValueError('Перекрытие от 10 до 85 %')
        count=0
        for h in self.holes:
            if not .01<=h.diameter<=100:
                raise ValueError('Диаметр вне диапазона 0,01–100 мм')
            count+=len(h.points(self.overlap))
            if count>30000:
                raise ValueError('Слишком много точек сверления')

    def state(self):
        return dict(job=self.job,version=1,source=self.source,overlap=self.overlap,notes=self.notes,done=self.done,
                   stock=self.stock,origin=self.origin,soldered=sorted(self.soldered),
                   changes=[[h.diameter,h.enabled] for h in self.holes])

    def save(self,path):
        self.validate()
        storage.save(self,path)

    def groups(self,ids=None,expand=True,local=False):
        groups={}
        for i,h in enumerate(self.holes):
            if not h.enabled or (ids is not None and i not in ids):
                continue
            group=groups.setdefault(h.diameter,{})
            if expand:
                group.update(dict.fromkeys((p,None) for p in h.points(self.overlap)))
            else:
                group[h.start,h.end]=None
        if local and self.origin is not None:
            return {d:[(self.local(a),self.local(b) if b else None) for a,b in groups[d]] for d in sorted(groups)}
        return {d:list(groups[d]) for d in sorted(groups)}


def atomic_write(path,data):
    import tempfile
    path=Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(data)
            f.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def coord(p):
    return 'X%.5fY%.5f'%p


def excellon(groups):
    if not groups:
        raise ValueError('Нет активных отверстий')
    rows=['M48','METRIC,TZ']+[f'T{i:02}C{d:.5f}' for i,d in enumerate(groups,1)]+['%','G90','G05']
    for i,items in enumerate(groups.values(),1):
        rows.append(f'T{i:02}')
        for a,b in items:
            rows.extend([coord(a)+'G85'+coord(b),'G05'] if b else [coord(a)])
    return '\r\n'.join(rows+['M30','']).encode('ascii')


def route(items):
    pool=[p for p,end in items]
    result=[]
    prev=(0,0)
    while pool:
        i=min(range(len(pool)),key=lambda i:math.dist(prev,pool[i]))
        prev=pool[i]
        result.append(prev)
        pool[i]=pool[-1]
        pool.pop()
    return result


def registration(a,b,A,B):
    check_point(A)
    check_point(B)
    length=math.dist(a,b)
    if length<1 or abs(math.dist(A,B)-length)>.100001:
        raise ValueError('Расстояния между реперами отличаются более чем на 0,10 мм или база короче 1 мм')
    def angle(p,q):
        return math.atan2(q[1]-p[1],q[0]-p[0])
    theta=angle(A,B)-angle(a,b)
    c,s=math.cos(theta),math.sin(theta)
    def transform(p):
        x,y=p[0]-a[0],p[1]-a[1]
        return A[0]+c*x-s*y,A[1]+s*x+c*y
    return transform


def gcode(points,diameter,safe,depth,feed,rpm,delay):
    if not points or not all(math.isfinite(n) and n>=.001 for n in (safe,depth,feed,rpm,delay)) or int(rpm)!=rpm:
        raise ValueError('Задайте все параметры сверления')
    rows=[f'(Drill {diameter:g} mm - Z0 board top)','G21 G17 G90 G94 G40 G49 G80 G54 G61.1',
          f'G0 Z{safe:.4f}',f'S{int(rpm)} M3',f'G4 P{delay:.3f}']
    for p in points:
        check_point(p)
        rows.extend(['G0 '+coord(p),f'G1 Z-{depth:.4f} F{feed:.3f}',f'G0 Z{safe:.4f}'])
    return ('\n'.join(rows+['M5','M2',''])).encode('ascii')
