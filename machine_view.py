"""XY and orthographic XYZ previews. Never executes G-code."""
import math
import re
from collections import defaultdict

from PyQt5.QtCore import Qt, QPointF, QRectF, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PyQt5.QtWidgets import QWidget


WORD = re.compile(r'([A-Z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))')
MAX_BYTES = 16*1024*1024


def arc(start,end,offsets,clockwise):
    """Approximate G17 helical arcs for display only. Send the original block."""
    x,y,z=start
    ex,ey,ez=end
    dx,dy=ex-x,ey-y
    chord=math.hypot(dx,dy)
    if 'R' in offsets:
        r=offsets['R']
        if not chord or chord>2*abs(r)+1e-6 or len(offsets)!=1:
            raise ValueError('Неверный радиус дуги.')
        k=math.sqrt(max(0,r*r-chord*chord/4))/chord
        if clockwise!=(r<0):
            k=-k
        i,j=dx/2-dy*k,dy/2+dx*k
    else:
        i,j=offsets.get('I',0),offsets.get('J',0)
    radius=math.hypot(i,j)
    if not radius or abs(radius-math.hypot(dx-i,dy-j))>.01:
        raise ValueError('Радиусы начала и конца дуги различаются.')
    angle=math.atan2(-j,-i)
    sweep=(math.atan2(dy-j,dx-i)-angle)%math.tau
    if clockwise:
        sweep-=math.tau
    elif not sweep:
        sweep=math.tau
    count=max(4,math.ceil(abs(sweep)*max(12,math.sqrt(radius/.08))))
    if count>50000:
        raise ValueError('Слишком большая дуга.')
    for k in range(1,count):
        t=angle+sweep*k/count
        yield x+i+radius*math.cos(t),y+j+radius*math.sin(t),z+(ez-z)*k/count
    yield end


def parse(data):
    """Preview metric absolute G17 jobs. Reject ambiguous positioning modes."""
    if len(data)>MAX_BYTES:
        raise ValueError('Для просмотра выберите файл до 16 МиБ.')
    lines=data.decode('utf-8-sig',errors='replace').splitlines()
    if len(lines)>500000:
        raise ValueError('В окне просмотра поддерживается до 500 000 строк.')
    pos=(0.,0.,0.)
    moves=[]
    motion=None
    for n,raw in enumerate(lines,1):
        line=re.sub(r'\([^()]*\)|;.*','',raw.upper()).strip()
        if not line or line=='%':
            continue
        coords={}
        offsets={}
        error=f'Строка {n} вне формата просмотра. Нужны G0–G3, XY (G17), мм, G90.'
        if WORD.sub('',line).strip():
            raise ValueError(error)
        for key,num in WORD.findall(line):
            val=float(num)
            if not math.isfinite(val):
                raise ValueError(error)
            if key=='G':
                if val in (0,1,2,3):
                    motion=int(val)
                elif val==80:
                    motion=None
                elif val not in (4,17,21,40,49,54,90,91.1,94):
                    raise ValueError(error)
            elif key in 'XYZIJR':
                dest=coords if key in 'XYZ' else offsets
                if abs(val)>100000 or key in dest:
                    raise ValueError(error)
                dest[key]=val
            elif key not in 'FSPMNT':
                raise ValueError(error)
        if coords or offsets:
            if motion is None or (motion<2 and offsets):
                raise ValueError(error)
            target=tuple(coords.get(key,v) for key,v in zip('XYZ',pos))
            points=arc(pos,target,offsets,motion==2) if motion>=2 else [target]
            for pt in points:
                moves.append((n,int(bool(motion)),pos,pt))
                pos=pt
                if len(moves)>750000:
                    raise ValueError('Слишком много участков траектории.')
    if not moves:
        raise ValueError('В УП нет перемещений.')
    return lines,moves


def example(laser):
    """Illustrative coupon in memory. Never sent to a serial port."""
    rows=['(PCB Workshop / XY preview)','G21 G90 G54']
    def route(points):
        for i,(x,y) in enumerate(points):
            rows.append(f'G{int(i>0)} X{x:.3f} Y{y:.3f}')
    def box(x,y,w,h,r):
        route([(x+r,y),(x+w-r,y),(x+w,y+r),(x+w,y+h-r),(x+w-r,y+h),
               (x+r,y+h),(x,y+h-r),(x,y+r),(x+r,y)])
    def ring(x,y,r):
        route([(x+r*math.cos(t*math.pi/12),y+r*math.sin(t*math.pi/12)) for t in range(25)])
    box(0,0,100,54,3)
    for x,y in [(4,4),(4,50),(96,50),(96,4)]:
        ring(x,y,1.7)
    if laser:
        box(40,17,20,20,.8)
        ring(44,33,1.1)
        for i in range(10):
            for side in (-1,1):
                y=18.9+i*1.8
                x=50+side*12
                box(x-1,y-.42,2,.84,.15)
                end=50+side*(35+2*(i%3))
                delta=(i-4.5)*2.3
                route([(x+side,y),(x+side*(10-abs(i-4.5)),y),
                       (x+side*(10-abs(i-4.5)+abs(delta)),y+delta),(end,y+delta)])
                ring(end+side*1.1,y+delta,1.1)
                box(y+23,27+side*12-1,.85,2,.15)
    else:
        for x in (76,8):
            for y in ((16,26,36) if x==76 else (36,26,16)):
                box(x,y,16,2.4,1.1)
        box(32,12,36,30,2)
        for i in range(5):
            box(36+i*6,16,4,22,1.7)
        for y in (5,49):
            for i in range(24):
                route([(15+i*3 if y==5 else 84-i*3,y)])
                rows.extend(['G1 Z-1.6','G0 Z3'])
    return ('\n'.join(rows)+'\n').encode()


class Plan(QWidget):
    cursorXY=pyqtSignal(float,float)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setMinimumSize(320,200)
        self.origin=QPointF()
        self.bounds=QRectF(0,0,100,54)
        self.rapid=True
        self.laser=False
        self.zoom=1.
        self.pan=QPointF()
        self.probe=None
        self.drag=None
        self.paths={}
        self.tool=QPointF()
        self.z=0.
        self.three=False
        self.yaw=-.48
        self.pitch=.78
        self.height_map=None
        self.orbit=None
        self.cache=None

    def load(self,moves,lines=None):
        self.moves=moves
        self.cache=None
        paths=defaultdict(QPainterPath)
        for n,kind,a,b in moves:
            if a[:2]!=b[:2]:
                path=paths[kind]
                path.moveTo(*a[:2])
                path.lineTo(*b[:2])
            elif kind and b[2]<a[2]:
                paths[2].addEllipse(QPointF(*b[:2]),.55,.55)
        self.paths=paths
        # Workshop drilling starts with a Z retract at unknown XY.
        start=next((i for i,m in enumerate(moves)
                    if m[2][:2]!=m[3][:2] or m[1] or
                    (lines and re.search(r'[XY]\s*[-+.0-9]',lines[m[0]-1],re.I))),0)
        xs=[m[3][0] for m in moves[start:]]
        ys=[m[3][1] for m in moves[start:]]
        self.bounds=QRectF(min(xs),min(ys),max(xs)-min(xs),max(ys)-min(ys))
        self.fit()

    def fit(self):
        self.zoom=1.
        self.pan=QPointF()
        self.update()

    def set_3d(self,active):
        self.three=active
        self.fit()

    def spatial(self,p):
        c=self.bounds.center()
        a,b=math.cos(self.yaw),math.sin(self.yaw)
        u,v=math.sin(self.pitch),math.cos(self.pitch)
        def project(x,y,z):
            x-=c.x()
            y-=c.y()
            return QPointF(a*x-b*y,u*(b*x+a*y)+v*z)
        if self.cache is None:
            paths=defaultdict(QPainterPath)
            for _,kind,q,r in self.moves:
                path=paths[kind]
                path.moveTo(project(*q))
                path.lineTo(project(*r))
            self.cache=paths
        plane=QTransform(a,u*b,-b,u*a,0.,0.)
        plane.translate(-c.x(),-c.y())
        r=self.bounds
        extent=plane.mapRect(r)
        for path in self.cache.values():
            extent=extent.united(path.controlPointRect())
        scale=min((self.width()-108)/max(10,extent.width()),(self.height()-88)/max(10,extent.height()))*self.zoom
        t=QTransform().translate(self.width()/2+self.pan.x(),self.height()/2+self.pan.y())
        t.scale(scale,-scale).translate(-extent.center().x(),-extent.center().y())
        p.setRenderHint(QPainter.Antialiasing)
        p.setTransform(plane*t)
        p.fillRect(r,QColor('#153339'))
        pen=QPen(QColor('#26444e'))
        pen.setCosmetic(True)
        p.setPen(pen)
        step=10**math.ceil(math.log10(23/scale))
        for i in range(-12,13):
            p.drawLine(QPointF(r.left()-20,i*step+c.y()),QPointF(r.right()+20,i*step+c.y()))
            p.drawLine(QPointF(i*step+c.x(),r.top()-20),QPointF(i*step+c.x(),r.bottom()+20))
        p.setTransform(t)
        for k,path in self.cache.items():
            if k or self.rapid:
                color=('#ffba62' if self.laser else '#59e2bf') if k else '#5981ab'
                pen=QPen(QColor(color),1.8 if k else 1,Qt.SolidLine if k else Qt.DashLine)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(path)
        p.resetTransform()
        x,y=self.tool.x(),self.tool.y()
        tip=t.map(project(x,y,self.z))
        p.setPen(QPen(QColor('#ffcf7e'),2))
        p.drawLine(tip,tip-QPointF(0,40))
        p.drawEllipse(tip,5,5)
        origin=QPointF(62,self.height()-55)
        for name,pt,color in [('X',QPointF(a,-u*b),'#ff8591'),('Y',QPointF(-b,-u*a),'#7fe3aa'),('Z',QPointF(0,-v),'#80baff')]:
            p.setPen(QPen(QColor(color),2))
            p.drawLine(origin,origin+pt*34)
            p.drawText(origin+pt*47,name)
        p.setPen(QColor('#99b6c8'))
        p.drawText(16,23,'XYZ   ·   ЛКМ — вращение    ПКМ — сдвиг    Колесо — масштаб')
        p.drawText(self.width()-150,23,f'Z   {self.z:.3f} мм')

    def matrix(self):
        r=self.bounds
        scale=min((self.width()-152)/max(10,r.width()),(self.height()-100)/max(10,r.height()))*self.zoom
        t=QTransform().translate(self.width()/2+12+self.pan.x(),self.height()/2+9+self.pan.y())
        return t.scale(scale,-scale).translate(-r.center().x(),-r.center().y())

    def mousePressEvent(self,event):
        self.orbit=self.three and event.button()==Qt.LeftButton
        self.drag=event.pos()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseReleaseEvent(self,event):
        self.drag=None
        self.setCursor(Qt.CrossCursor)

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            delta=event.pos()-self.drag
            if self.orbit:
                self.yaw+=delta.x()*.01
                self.pitch=max(-1.5,min(1.5,self.pitch+delta.y()*.01))
                self.cache=None
            else:
                self.pan+=QPointF(delta)
            self.drag=event.pos()
            self.update()
        pt=self.matrix().inverted()[0].map(QPointF(event.pos()))
        self.cursorXY.emit(pt.x(),pt.y())

    def wheelEvent(self,event):
        pos=event.position()
        center=self.matrix().inverted()[0].map(pos)
        self.zoom=min(40,max(.2,self.zoom*1.2**(event.angleDelta().y()/120)))
        if not self.three:self.pan+=pos-self.matrix().map(center)
        self.update()

    def mouseDoubleClickEvent(self,event):
        self.fit()

    def paintEvent(self,event):
        p=QPainter(self)
        w,h=self.width(),self.height()
        p.fillRect(self.rect(),QColor('#0d151e'))
        if self.three:
            self.spatial(p)
            p.end()
            return
        tr=self.matrix()
        scale=tr.m11()
        inv=tr.inverted()[0]
        area=inv.mapRect(QRectF(self.rect()))
        step=10**math.floor(math.log10(82/scale))
        step*=next(n for n in (1,2,5,10) if n*step*scale>=62)
        p.setFont(QFont('DejaVu Sans Mono',8))
        p.fillRect(0,0,w,24,QColor('#14202b'))
        p.fillRect(0,0,38,h,QColor('#14202b'))
        for axis in (0,1):
            lo,hi=(area.left(),area.right()) if not axis else (area.top(),area.bottom())
            for i in range(math.floor(lo*5/step),math.ceil(hi*5/step)+1):
                v=i*step/5
                pt=tr.map(QPointF(v,v))
                x,y=round(pt.x()),round(pt.y())
                major=i%5==0
                p.setPen(QColor('#253745' if major else '#15222d'))
                if axis and y>24:
                    p.drawLine(38,y,w,y)
                elif not axis and x>38:
                    p.drawLine(x,24,x,h)
                else:
                    continue
                if major:
                    p.setPen(QColor('#869daf'))
                    p.drawText(QRectF(0,y-9,38,18) if axis else QRectF(x-24,0,48,22),Qt.AlignCenter,f'{v:g}')
        p.setClipRect(38,24,w,h)
        p.setRenderHint(QPainter.Antialiasing)
        r=tr.mapRect(self.bounds)
        p.fillRect(r,QColor(35,91,92,32))
        if self.probe:
            nx,ny=self.probe
            for i in range(nx):
                for j in range(ny):
                    pt=QPointF(r.left()+i*r.width()/(nx-1),r.top()+j*r.height()/(ny-1))
                    p.setPen(QPen(QColor('#b599fb'),1.4))
                    z=self.height_map.values.get((i,ny-1-j)) if self.height_map else None
                    if z is not None:
                        p.setBrush(QColor('#ed9e65' if z>0 else '#779cfa'))
                        if r.width()/nx>46 and r.height()/ny>23:
                            p.drawText(pt+QPointF(-18,-8),f'{z:+.3f}')
                    else:
                        p.setBrush(Qt.NoBrush)
                    p.drawEllipse(pt,4,4)
            p.setBrush(Qt.NoBrush)
        accent=QColor('#ffba62' if self.laser else '#59e2bf')
        p.setTransform(tr)
        for key,path in self.paths.items():
            if key==0 and not self.rapid:
                continue
            pen=QPen(accent if key else QColor('#547da1'),1.9 if key else 1.15,
                     Qt.SolidLine if key else Qt.DashLine,Qt.RoundCap,Qt.RoundJoin)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawPath(path)
        p.resetTransform()
        center=tr.map(self.origin)
        for dx,dy,col,name in [(30,0,'#ff838a','X'),(0,-30,'#80e599','Y')]:
            p.setPen(QPen(QColor(col),2))
            p.drawLine(center,center+QPointF(dx,dy))
            p.drawText(center+QPointF(dx+3,dy-3),name)
        pos=tr.map(self.tool)
        p.setPen(QPen(QColor('#ffcc70'),1.5))
        p.setBrush(QColor(255,199,90,45))
        p.drawEllipse(pos,10,10)
        for a,b in [(0,16),(16,0)]:
            p.drawLine(pos-QPointF(a,b),pos+QPointF(a,b))
        if r.width()>145 and r.top()>53:
            p.setPen(QPen(QColor('#547286'),1))
            for x in (r.left(),r.right()):
                p.drawLine(QPointF(x,r.top()-7),QPointF(x,r.top()-20))
            p.drawLine(r.topLeft()+QPointF(0,-14),r.topRight()+QPointF(0,-14))
            caption=f'{self.bounds.width():g} мм'
            rect=QRectF(r.center().x()-42,r.top()-24,84,20)
            p.fillRect(rect,QColor('#0d151e'))
            p.setPen(QColor('#afc3d3'))
            p.drawText(rect,Qt.AlignCenter,caption)
        p.end()
