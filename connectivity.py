"""EasyEDA flying-probe contacts and optional copper highlighting for two-layer boards."""
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QPainterPath, QPainterPathStroker, QTransform


class Grid:
    """Broad phase in mm. Large polygons stay in one overflow list."""
    def __init__(self):
        self.cells=defaultdict(list)
        self.large=[]

    def keys(self,rect):
        x1,x2=math.floor(rect.left()/5),math.floor(rect.right()/5)
        y1,y2=math.floor(rect.top()/5),math.floor(rect.bottom()/5)
        if (x2-x1+1)*(y2-y1+1)>256:
            return None
        return ((x,y) for x in range(x1,x2+1) for y in range(y1,y2+1))

    def insert(self,i,rect):
        keys=self.keys(rect)
        if keys is None:
            self.large.append(i)
        else:
            for k in keys:self.cells[k].append(i)

    def query(self,rect):
        candidates=set(self.large)
        keys=self.keys(rect)
        if keys is None:
            for cell in self.cells.values():candidates.update(cell)
        else:
            for k in keys:candidates.update(self.cells.get(k,()))
        return candidates


def natural(s):
    return [int(x) if x.isdigit() else x.casefold() for x in re.split(r'(\d+)', s)]


@dataclass(frozen=True)
class Pin:
    ref: str
    number: str
    net: str
    x: float
    y: float
    side: str
    width: float
    height: float
    angle: float
    shape: str

    @property
    def name(self):
        return f'{self.ref}.{self.number}'

    def footprint(self):
        path = QPainterPath()
        w, h = self.width, self.height
        rect = QRectF(-w/2, -h/2, w, h)
        if self.shape == 'C':
            path.addEllipse(rect)
        elif self.shape == 'O':
            path.addRoundedRect(rect, min(w,h)/2, min(w,h)/2)
        else:
            path.addRect(rect)
        tr = QTransform()
        tr.translate(self.x, self.y)
        tr.rotate(self.angle)
        return tr.map(path)


def rows(table):
    for row in table['rows']:
        yield dict(zip(table['fields'], row, strict=True))


def parse_pins(data):
    doc = json.loads(data)
    unit = {'mil': .0254, 'mm': 1, 'inch': 25.4}.get(doc['lengthUnit'].lower())
    if not unit:
        raise ValueError('Неизвестные единицы FlyingProbeTesting')
    refs = {str(c['COMPONENT_NAME']) for c in rows(doc['components'])}
    unique = {}
    for item in rows(doc['pins']):
        key = str(item['PIN_NAME'])
        cuts = [i for i, ch in enumerate(key) if ch == '_' and key[:i] in refs]
        if not cuts:
            continue
        i = cuts[-1]
        ref, number = key[:i], key[i+1:]
        x, y, w, h = (float(item[k])*unit for k in ('PIN_X','PIN_Y','PAD_SIZEX','PAD_SIZEY'))
        angle = float(item['PAD_ANGLE'])
        if not all(math.isfinite(v) for v in (x,y,w,h,angle)) or min(w,h)<=0:
            raise ValueError('Некорректная геометрия вывода '+key)
        side = str(item['LAYER']).upper()
        if item['PIN_TYPE']=='DIP' or float(item.get('HOLE_SIZE') or 0)>0:
            side='TB'
        if side not in ('T','B','TB'):
            raise ValueError('Неизвестный слой вывода '+key)
        net = str(item['NET_NAME'] or '').strip()
        pin = Pin(ref,number,net,x,y,side,w,h,angle,str(item['PAD_SHAPE']))
        unique.setdefault(pin, pin)
    if not unique:
        raise ValueError('В FlyingProbeTesting нет площадок')
    return sorted(unique, key=lambda a: (natural(a.ref),natural(a.number)))


class Connectivity:
    def __init__(self, data):
        self.pins = parse_pins(data)
        self.refs = defaultdict(list)
        self.nets = defaultdict(list)
        self.sides = {'T': [], 'B': []}
        self.paths = []
        self.pin_grid={s:Grid() for s in "TB"}
        self.net_grid={s:Grid() for s in "TB"}
        self.named=[]
        self.copper = {}
        self.conflicts = {}
        for i,pin in enumerate(self.pins):
            self.refs[pin.ref].append(i)
            if pin.net:
                self.nets[pin.net].append(i)
            self.paths.append(pin.footprint())
            for side in pin.side:
                self.sides[side].append(i)
                self.pin_grid[side].insert(i,self.paths[i].boundingRect())

    def pin_at(self, side, pos, tolerance):
        # Prefer actual pad area over nearby centres, especially on fine pitches.
        point=QPointF(*pos)
        target=QRectF(pos[0]-tolerance,pos[1]-tolerance,2*tolerance,2*tolerance)
        candidates=[]
        for i in self.pin_grid[side].query(target):
            path=self.paths[i]
            if path.boundingRect().intersects(target) and path.intersects(target):
                pin=self.pins[i]
                candidates.append((not path.contains(point),math.hypot(pin.x-pos[0],pin.y-pos[1]),i))
        return min(candidates)[2] if candidates else None

    def trace(self, layers, holes):
        # Project the *known* pin names onto contiguous copper. Never join logical
        # nets just because two shapes touch. Leave ambiguous islands unassigned.
        self.named=[]
        self.net_grid={s:Grid() for s in "TB"}
        self.copper={}
        self.conflicts={}
        pours=set()
        shapes=[]
        by_side={'T':[],'B':[]}
        for side in by_side:
            artwork=layers.get('G'+side+'L',[])
            if any(clear for _,_,_,clear in artwork):
                return
            for path,width,fill,_ in artwork:
                if not fill:
                    stroke=QPainterPathStroker()
                    stroke.setWidth(width)
                    stroke.setCapStyle(Qt.RoundCap)
                    stroke.setJoinStyle(Qt.RoundJoin)
                    if path.elementCount()>2:
                        # Small independent segments avoid false intersections
                        # of stroked bends. Bound the cost of long pour borders.
                        step=12 if path.elementCount()>100 else 1
                        for start in range(0,path.elementCount()-1,step):
                            pt=path.elementAt(start)
                            part=QPainterPath(QPointF(pt.x,pt.y))
                            for k in range(start+1,min(start+step+1,path.elementCount())):
                                pt=path.elementAt(k)
                                part.lineTo(pt.x,pt.y)
                            by_side[side].append(len(shapes))
                            shapes.append(stroke.createStroke(part))
                        continue
                    path=stroke.createStroke(path)
                if fill and path.elementCount()>100:pours.add(len(shapes))
                by_side[side].append(len(shapes))
                shapes.append(path)
        bounds=[s.boundingRect() for s in shapes]
        parents=list(range(len(shapes)))

        def root(i):
            while parents[i]!=i:
                parents[i]=parents[parents[i]]
                i=parents[i]
            return i

        def join(indices):
            if indices:
                a=root(indices[0])
                for i in indices[1:]:
                    parents[root(i)]=a

        grids={side:Grid() for side in by_side}

        def under(side,point):
            ids=grids[side].query(QRectF(point,point))
            return [j for j in ids if bounds[j].contains(point) and shapes[j].contains(point)]

        for side,indices in by_side.items():
            grid=grids[side]
            for i in sorted(indices,key=pours.__contains__):
                for j in grid.query(bounds[i]):
                    if not bounds[i].intersects(bounds[j]) or root(i)==root(j):continue
                    if i in pours:
                        # Conservative interior test instead of all edge pairs.
                        # Also seed fills at the actual via and pin positions below.
                        if j in pours:continue
                        c=bounds[j].center()
                        if shapes[j].contains(c) and shapes[i].contains(c):join([i,j])
                    elif shapes[i].intersects(shapes[j]):join([i,j])
                grid.insert(i,bounds[i])
        for h in holes:
            if h.kind=='via':
                pos=QPointF(*h.start)
                join(under('T',pos)+under('B',pos))
        seeds=[]
        for pin in self.pins:
            ids=[j for side in pin.side for j in under(side,QPointF(pin.x,pin.y))]
            if ids:
                join(ids)
                if pin.net:
                    seeds.append((ids[0],pin.net))
        names=defaultdict(set)
        for i,net in seeds:
            names[root(i)].add(net)
        for group in names.values():
            if len(group)>1:
                for net in group:
                    self.conflicts.setdefault(net,set()).update(group-{net})
        for side,indices in by_side.items():
            result=defaultdict(list)
            for i in indices:
                nets=names[root(i)]
                if len(nets)==1:
                    net=next(iter(nets))
                    self.net_grid[side].insert(len(self.named),bounds[i])
                    self.named.append((net,shapes[i]))
                    result[net].append(shapes[i])
            self.copper[side]=result

    def net_at(self,side,pos):
        point=QPointF(*pos)
        for i in self.net_grid[side].query(QRectF(point,point)):
            net,path=self.named[i]
            if path.boundingRect().contains(point) and path.contains(point):
                return net
        return ''
