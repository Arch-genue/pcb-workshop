"""Geometry in board millimetres. GRBL output uses the project's XY datum."""
import math
from PyQt5.QtCore import Qt,QPointF,QRectF
from PyQt5.QtGui import QPainterPath,QPainterPathStroker,QTransform,QFont,QColor,QPen
from project import coord,check_point


def stroke(path,width):
    tool=QPainterPathStroker()
    tool.setWidth(width)
    tool.setJoinStyle(Qt.RoundJoin)
    tool.setCapStyle(Qt.RoundCap)
    tool.setCurveThreshold(.002)
    return tool.createStroke(path)


def circle(pt,d):
    path=QPainterPath()
    path.addEllipse(QPointF(*pt),d/2,d/2)
    return path


def stock(p):
    l,b,r,t=p.bounds
    w,h=p.stock
    return QRectF((l+r-w)/2,(b+t-h)/2,w,h)


def require_stock(p):
    l,b,r,t=p.bounds
    if r-l>p.stock[0]+1e-6 or t-b>p.stock[1]+1e-6:
        raise ValueError('Увеличьте заготовку до размеров платы в окне «Настройки проекта».')


def outline(layers):
    # Join individual D02 strokes by their endpoints. Never substitute a bounding box.
    parts=[]
    for path,width,fill,clear in layers.get('GKO',[]):
        if clear:raise ValueError('Сложная полярность GKO')
        for poly in path.toSubpathPolygons():
            pts=[(q.x(),q.y()) for q in poly]
            if len(pts)>1:
                if fill and pts[0]!=pts[-1]:pts.append(pts[0])
                parts.append(pts)
    if not parts:raise ValueError('Нет контура GKO')
    out=QPainterPath()
    while parts:
        pts=parts.pop()
        while math.dist(pts[0],pts[-1])>.00002:
            for i,other in enumerate(parts):
                if math.dist(pts[-1],other[-1])<.00002:other.reverse()
                if math.dist(pts[-1],other[0])<.00002:
                    pts.extend(parts.pop(i)[1:])
                    break
            else:raise ValueError('Разрыв контура GKO')
        if len(pts)<4:raise ValueError('Некорректный контур GKO')
        out.moveTo(*pts[0])
        for pt in pts[1:-1]:out.lineTo(*pt)
        out.closeSubpath()
    return out


def draw(painter,items,color,background=Qt.white):
    for path,width,fill,clear in items:
        ink=QColor(background if clear else color)
        painter.setBrush(ink if fill else Qt.NoBrush)
        painter.setPen(QPen(ink,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin) if width else Qt.NoPen)
        painter.drawPath(path)


def marking(job,pattern):
    from datetime import date
    import re
    number=job.get('serial') or job.get('preview',1)
    day=job.get('date',date.today().isoformat())
    fields={'project':str(job.get('project','')),'rev':str(job.get('rev',1)).zfill(2),
            'year':day[:4],'date':day,'batch':str(job.get('batch',number)).zfill(3)}
    def expand(m):
        key=m[1]
        if key.startswith('id'):
            if ':' in key:return str(number).zfill(int(key.split(':')[1]))
            return str(number).zfill(4) if not job.get('legacy') else str(number)
        return fields[key]
    return re.sub(r'\{(id(?::0?[1-9])?|rev|project|date|year|batch)\}',expand,pattern)


def mark_path(job,mark):
    side,x,y,pattern,h=mark
    path=QPainterPath()
    font=QFont('DejaVu Sans')
    font.setBold(True)
    font.setPixelSize(200)
    path.addText(0,0,font,marking(job,pattern))
    box=path.boundingRect()
    if box.isEmpty():raise ValueError('Пустая надпись')
    k=h/box.height()
    tr=QTransform().translate(x,y).scale(k if side=='T' else -k,-k)
    return tr.translate(-box.center().x(),-box.center().y()).map(path)


def grid(rect):
    if rect.width()*rect.height()>1e7:raise ValueError('Слишком большой регион Gerber')
    for x in range(math.floor(rect.left()/4),math.floor(rect.right()/4)+1):
        for y in range(math.floor(rect.top()/4),math.floor(rect.bottom()/4)+1):
            yield x,y


def artwork(p,layers,side,kind):
    key='G'+side+kind
    if key not in layers and (kind!='O' or key in p.layers):
        raise ValueError('Нет доступного слоя '+key)
    items=list(layers.get(key,[]))
    if kind=='O':
        items.extend((mark_path(p.job,m),0,True,False) for m in p.job['marks'] if m[0]==side)
    if kind=='S':
        # Keep hand-soldered vias open even for a tented source Gerber.
        # Index openings once, avoiding a scan of all pads for each via.
        cells={}
        for path,clear in shapes(items):
            for cell in grid(path.boundingRect()):cells.setdefault(cell,[]).append((path,clear))
        rings={}
        for path,width,fill,clear in layers.get('G'+side+'L',[]):
            if not fill or clear:continue
            box=path.boundingRect()
            if abs(box.width()-box.height())>.0001 or path.elementCount()!=13:continue
            key=round(box.center().x(),4),round(box.center().y(),4)
            rings[key]=box.width()
        for h in p.holes:
            if h.kind!='via':continue
            pt=QPointF(*h.center)
            candidates=cells.get((math.floor(pt.x()/4),math.floor(pt.y()/4)),[])
            if not next((not clear for path,clear in reversed(candidates) if path.contains(pt)),False):
                ring=rings.get(tuple(round(value,4) for value in h.center))
                if not ring:raise ValueError('Не найдено кольцо закрытого Via. Проверьте медь и маску.')
                items.append((circle(h.center,ring+.1),0,True,False))
    return items


def shapes(items):
    for path,w,fill,clear in items:
        if fill:yield path,clear
        if w:yield stroke(path,w),clear


def keepouts(p,layers,d,clearance):
    require_stock(p)
    if p.inner or not all(k in layers for k in ('GTL','GBL','GKO')):
        raise ValueError('Для новых реперов нужна двухслойная плата с GTL, GBL и GKO')
    # Ignore negative polarity here deliberately. False positives are preferable.
    size=d+2*clearance
    yield stroke(outline(layers),size)
    for key in ('GTL','GBL'):
        for path,w,fill,clear in layers[key]:
            if clear:continue
            if fill:yield path
            yield stroke(path,w+size)
    for h in p.holes:
        width=max(h.original or 0,h.diameter)+size
        if h.end:
            path=QPainterPath(QPointF(*h.start))
            path.lineTo(*h.end)
            yield stroke(path,width)
        else:yield circle(h.start,width)


def check_refs(p,blocked):
    j=p.job
    gap=j['clearance']
    d=j['drill']
    margin=d/2+gap
    seen=[]
    for x,y,i in j['refs']:
        pt=QPointF(x,y)
        if not stock(p).adjusted(margin,margin,-margin,-margin).contains(pt):
            raise ValueError('Репер слишком близко к краю заготовки')
        if any(math.dist((x,y),q)<d+gap for q in seen):
            raise ValueError('Реперы слишком близко')
        if i is None:
            if blocked is None or any(path.contains(pt) for path in blocked):
                raise ValueError('Зона занята или не проверена')
        else:
            h=p.holes[i]
            if not h.enabled or h.end or d>min(h.diameter,h.original or h.diameter)+1e-6:
                raise ValueError('Выберите включённое круглое отверстие не меньше сверла')
        seen.append((x,y))
    return seen


def polygons(path):
    for poly in path.toSubpathPolygons(QTransform().scale(200,200)):
        yield [(q.x()/200,q.y()/200) for q in poly]


def hatch(edge,items,pitch,inverse):
    """Scan conversion with odd/even fill per shape and Gerber paint order."""
    box=edge.boundingRect()
    if not .01<=pitch<=2 or box.height()/pitch>60000:
        raise ValueError('Проверьте шаг штриховки')
    n=math.ceil(box.height()/pitch)
    step=box.height()/n
    start=box.top()+step/2
    rows=[[] for _ in range(n)]
    clear=[False]
    count=0
    for index,(path,negative) in enumerate([(edge,False),*shapes(items)]):
        if index:clear.append(negative)
        for pts in polygons(path):
            for (x,y),(u,v) in zip(pts,pts[1:]+pts[:1]):
                if y==v:continue
                a,b=sorted((y,v))
                for k in range(max(0,math.ceil((a-start)/step)),min(n,math.ceil((b-start)/step))):
                    count+=1
                    if count>1800000:raise ValueError('Слишком много сегментов. Увеличьте шаг.')
                    rows[k].append((x+(u-x)*(start+k*step-y)/(v-y),index))
    for k,row in enumerate(rows):
        active=set()
        y=start+step*k
        spans=[]
        left=None
        for x,index in sorted(row):
            active.symmetric_difference_update((index,))
            top=max(active,default=0)
            on=0 in active and (bool(top and not clear[top])!=inverse)
            if on and left is None:left=x
            if not on and left is not None:
                if x-left>.0001:
                    if spans and left-spans[-1][1]<.00001:spans[-1]=(spans[-1][0],x)
                    else:spans.append((left,x))
                left=None
        for x,u in (reversed(spans) if k%2 else spans):
            yield ((u,y),(x,y)) if k%2 else ((x,y),(u,y))


def scan(p,layers,side,kind,pitch,inverse,protect=False):
    items=artwork(p,layers,side,kind)
    if not any(not clear for _,_,_,clear in items):
        raise ValueError('Нет рисунка шелкографии на стороне '+side if kind=='O' else 'Слой маски пуст')
    edge=outline(layers)
    if kind=='O':
        # Avoid exposing the whole board when all ink lies outside its outline.
        if not any(hatch(edge,items,pitch,False)):
            raise ValueError('Шелкография не попала в растр. Проверьте сторону и шаг.')
        if protect:
            # Final paint suppresses the beam in either exposure polarity.
            for path,clear in shapes(artwork(p,layers,side,'S')):
                if not clear:items.append((path,0,True,not inverse))
            for h in p.holes:
                area=stroke(segment(h.start,h.end),h.diameter) if h.end else circle(h.start,h.diameter)
                items.append((area,0,True,not inverse))
    return list(hatch(edge,items,pitch,inverse))


def positive(*values):
    if not all(math.isfinite(v) and .001<=v<=100000 for v in values):
        raise ValueError('Заполните параметры станка положительными числами')


def program(rows):
    return ('\n'.join(rows+['M5','M2',''])).encode('ascii')


def laser_blocks(blocks,maximum):
    """Emit contiguous raster jobs with explicit, unpowered positioning."""
    positive(maximum)
    rows=['(GRBL 1.1 LASER - CHECK $32=1)','M5','G21 G17 G90 G94 G54','M4 S0']
    for name,feed,power,lines in blocks:
        positive(feed,power)
        if power>maximum or int(power)!=power:raise ValueError('Проверьте S и предел $30')
        if name:rows.append(f'({name} F{feed:g} S{int(power)})')
        rows.append(f'F{feed:.3f}')
        start=len(rows)
        for a,b in lines:
            rows.extend(['G0 '+coord(a)+' S0','G1 '+coord(b)+f' S{int(power)}'])
        if len(rows)==start:raise ValueError('Нет линий обработки')
    if len(rows)==4:raise ValueError('Нет линий обработки')
    return program(rows)


def laser(p,lines,side,feed,power,maximum):
    def point(pt):
        x,y=p.local(pt)
        return (-x if side=='B' else x,y)
    return laser_blocks([('',feed,power,((point(a),point(b)) for a,b in lines))],maximum)


def split_tabs(loop,width):
    """Split the compensated loop into four bridges and four cutting sections."""
    length=sum(math.dist(a,b) for a,b in zip(loop,loop[1:]))
    if length<8*width:raise ValueError('Мало места для четырёх перемычек')
    limits=[length*(2*k+1)/8+sign*width/2 for k in range(4) for sign in (-1,1)]
    parts=[[loop[0]]]
    distance=0.
    for a,b in zip(loop,loop[1:]):
        size=math.dist(a,b)
        if not size:continue
        while limits and limits[0]<=distance+size:
            fraction=(limits.pop(0)-distance)/size
            point=tuple(x+fraction*(y-x) for x,y in zip(a,b))
            parts[-1].append(point)
            parts.append([point])
        if parts[-1][-1]!=b:parts[-1].append(b)
        distance+=size
    return parts


def spindle(paths,safe,depth,step,plunge,feed,speed,delay,tabs=0,contours=1):
    positive(safe,depth,step,plunge,feed,speed,delay)
    if not paths or depth>5 or safe>50 or math.ceil(depth/step)>200 or int(speed)!=speed:
        raise ValueError('Проверьте глубину, отвод, S и количество проходов')
    rows=['(GRBL 1.1 SPINDLE - CHECK $32=0 - Z0 TOP)','M5','G21 G17 G90 G94 G54 G40 G49 G80',
          f'G0 Z{safe:.4f}',f'M3 S{int(speed)}',f'G4 P{delay:.3f}']
    for index,path in enumerate(paths):
        for pt in path:check_point(pt)
        parts=split_tabs(path,tabs) if tabs and index>=len(paths)-contours else [path]
        for n in range(1,math.ceil(depth/step)+1):
            z=min(depth,n*step)
            rows.extend(['G0 '+coord(path[0]),f'G1 Z-{z:.4f} F{plunge:.3f}'])
            for k,part in enumerate(parts):
                if k and z>1.2:
                    target=1.2 if k%2 else z
                    rows.append(f'G1 Z-{target:.4f} F{plunge:.3f}')
                for i,pt in enumerate(part[1:]):
                    rows.append('G1 '+coord(pt)+(f' F{feed:.3f}' if i==0 else ''))
            rows.append(f'G0 Z{safe:.4f}')
            if len(rows)>500000:raise ValueError('Разделите задание на части')
    return program(rows)


def mill_paths(p,layers,d,slots,contour):
    positive(d)
    require_stock(p)
    paths=[]
    if slots:
        for h in p.holes:
            if not h.end or not h.enabled:continue
            width=h.original or h.diameter
            if d>width+1e-6:raise ValueError(f'Паз {width:g} мм уже фрезы')
            pts=[h.start,h.end]
            line=QPainterPath(QPointF(*h.start))
            line.lineTo(*h.end)
            passes=math.ceil((width-d)/(.7*d)-1e-8)
            for i in range(1,passes+1):
                poly,=polygons(stroke(line,(width-d)*i/passes))
                if poly[0]!=poly[-1]:poly.append(poly[0])
                # Connect concentric passes inside the pocket.
                pts.extend(poly)
            paths.append(pts)
        if not paths:raise ValueError('Нет включённых пазов')
    if contour:
        if hasattr(p,'tiles'):
            if d>p.panel_gap+1e-6:raise ValueError('Увеличьте зазор между платами до диаметра фрезы')
            # Each tile has its own exterior. Cut all internal slots first.
            for tile in p.tiles:
                paths.extend(mill_paths_single(tile,d))
        else:paths.extend(mill_paths_single(layers,d))
    if any(not stock(p).contains(QPointF(*q)) for pts in paths for q in pts):
        raise ValueError('Центр инструмента выходит за заготовку')
    return paths


def mill_paths_single(layers,d):
    edge=outline(layers)
    loops=list(polygons(edge))
    if len(loops)>1:
        candidates=[]
        for loop in loops:
            candidate=QPainterPath(QPointF(*loop[0]))
            for pt in loop[1:]:candidate.lineTo(*pt)
            candidates.append(candidate)
        edge=max(candidates,key=lambda path:path.boundingRect().width()*path.boundingRect().height())
        if any(not edge.contains(path) for path in candidates if path is not edge):
            raise ValueError('В GKO несколько внешних контуров')
    tr=QTransform().scale(100,100)
    shape=tr.map(edge)
    offset=shape.united(stroke(shape,d*100))
    loops=list(polygons(tr.inverted()[0].map(offset)))
    if len(loops)!=1:raise ValueError('Неоднозначная коррекция радиуса')
    loop=loops[0]
    if loop[0]!=loop[-1]:loop.append(loop[0])
    return [loop]


def silk_check(p,layers,side,min_line,min_height,gap):
    """Report source primitives, without guessing text from flattened Gerber."""
    items=artwork(p,layers,side,'O')
    edge=outline(layers)
    rims={}
    for pts in polygons(edge):
        for a,b in zip(pts,pts[1:]):
            rim=stroke(segment(a,b),2*gap)
            for cell in grid(rim.boundingRect()):rims.setdefault(cell,[]).append(rim)
    windows=list(shapes(artwork(p,layers,side,'S')))
    zones=[]
    for path,clear in windows:
        if not clear:
            zones.extend([path,stroke(path,2*gap)])
    zones.extend(circle(h.start,h.diameter+2*gap) if not h.end else
                 stroke(segment(h.start,h.end),h.diameter+2*gap) for h in p.holes)
    cells={}
    for zone in zones:
        for cell in grid(zone.boundingRect()):cells.setdefault(cell,[]).append(zone)
    errors=[]
    for item in items:
        path,w,fill,clear=item
        if clear:continue
        reasons=[]
        if w and w<min_line:reasons.append('штрих')
        for area,_ in shapes([item]):
            if not edge.contains(area.pointAtPercent(0)) or any(
                    rim.intersects(area) for cell in grid(area.boundingRect()) for rim in rims.get(cell,())):reasons.append('край')
            if any(zone.intersects(area) for cell in grid(area.boundingRect()) for zone in cells.get(cell,())):
                reasons.append('окно / отверстие')
        if reasons:errors.append((item,', '.join(dict.fromkeys(reasons))))
    for m in p.job['marks']:
        if m[0]==side and m[4]<min_height:
            errors.append(((mark_path(p.job,m),0,True,False),'высота'))
    return errors


def segment(a,b):
    path=QPainterPath(QPointF(*a))
    path.lineTo(*b)
    return path
