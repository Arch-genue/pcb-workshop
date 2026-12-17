"""GRBL work coordinates, probing cycles and interpolation. No I/O."""
import math
import re
from grbl import command


def outline(bounds,feed,lit=False):
    x,y,u,v=bounds.getCoords()
    if x==u and y==v:
        raise ValueError('У задания нет границ XY.')
    path=[f'G1 X{a:.5f} Y{b:.5f} F{feed}' for a,b in [(x,y),(u,y),(u,v),(x,v),(x,y)]]
    setup=['M5','G21 G90 G54 G94']
    if not lit:return setup+path
    return setup+[path[0]+' S0','M4 S0']+[line+' S1' for line in path[1:]]+['M5 S0','G0']


def probe_z(controller,depth,feed,plate,retract):
    yield 'M5'
    yield 'G21 G94 G54 G91'
    yield f'G38.2 Z-{depth:.4f} F{feed}'
    if controller.contact is None:
        raise ValueError('Нет данных щупа.')
    # The stopped position can differ from the actual PRB trigger position.
    target=controller.contact[2]+retract
    yield 'G90'
    yield f'G53 G0 Z{target:.4f}'
    yield f'G10 L20 P1 Z{plate+retract:.4f}'


class HeightMap:
    def __init__(self,bounds,nx,ny,wco):
        self.x,self.y,self.right,self.top=bounds.getCoords()
        self.nx,self.ny=nx,ny
        self.dx=bounds.width()/(nx-1)
        self.dy=bounds.height()/(ny-1)
        if min(self.dx,self.dy)<.01:
            raise ValueError('Для сетки нужна ненулевая площадь XY.')
        self.wco=wco
        self.values={}

    @property
    def complete(self):
        return len(self.values)==self.nx*self.ny

    def points(self):
        for j in range(self.ny):
            for i in (range(self.nx) if j%2==0 else reversed(range(self.nx))):
                yield i,j,self.x+i*self.dx,self.y+j*self.dy

    def measure(self,c,depth,feed,plate):
        height=c.work[2]
        yield 'M5'
        yield 'G21 G90 G54 G94'
        for i,j,x,y in self.points():
            if self.wco!=c.wco:
                raise ValueError('Изменилась рабочая система координат.')
            yield f'G0 X{x:.5f} Y{y:.5f}'
            yield f'G38.2 Z{height-depth:.5f} F{feed}'
            if c.contact is None or self.wco!=c.wco:
                raise ValueError('Нет достоверного результата промера.')
            a,b,z=[m-o for m,o in zip(c.contact,self.wco)]
            if math.hypot(a-x,b-y)>.1 or not height-depth-.01<=z<height:
                raise ValueError('Точка касания вне ожидаемого хода.')
            self.values[i,j]=z-plate
            yield f'G0 Z{height:.5f}'

    def correction(self,x,y):
        if not self.complete or not (self.x-1e-5<=x<=self.right+1e-5 and self.y-1e-5<=y<=self.top+1e-5):
            raise ValueError('Нет промера в точке обработки.')
        u,v=(x-self.x)/self.dx,(y-self.y)/self.dy
        i,j=max(0,min(self.nx-2,int(u))),max(0,min(self.ny-2,int(v)))
        u-=i
        v-=j
        z=self.values
        return ((1-u)*(1-v)*z[i,j]+u*(1-v)*z[i+1,j]+
                (1-u)*v*z[i,j+1]+u*v*z[i+1,j+1])

    def compensate(self,lines,moves):
        if not self.complete:
            raise ValueError('Промер не завершён.')
        if not lines or 'GRBL 1.1 SPINDLE' not in lines[0]:
            raise ValueError('Компенсация доступна для фрезерных УП PCB Workshop.')
        table={n:(kind,a,b) for n,kind,a,b in moves}
        if len(table)!=len(moves):
            raise ValueError('Компенсация дуг не поддерживается.')
        top=max(0.,max(self.values.values()))
        for n,raw in enumerate(lines,1):
            if n not in table:
                yield n,raw
                continue
            kind,a,b=table[n]
            if not kind:
                if b[2]<=top:
                    raise ValueError('Отвод Z ниже верхней точки карты.')
                yield n,raw
                continue
            if not re.fullmatch(r'G1(?:[XYZF][+-]?[0-9.]+)+',command(raw)):
                raise ValueError('Для компенсации нужна линейная УП Workshop.')
            feed=re.search(r'F[0-9.]+',command(raw))
            count=max(1,math.ceil(math.dist(a[:2],b[:2])/min(2,self.dx/2,self.dy/2)))
            for k in range(1,count+1):
                x,y,z=[s+(t-s)*k/count for s,t in zip(a,b)]
                z+=self.correction(x,y)
                yield n,f'G1X{x:.5f}Y{y:.5f}Z{z:.5f}'+(feed[0] if feed and k==1 else '')


def prepare(lines,moves,laser,maximum,surface=None):
    if ('GRBL 1.1 LASER' in lines[0] and not laser) or ('GRBL 1.1 SPINDLE' in lines[0] and laser):
        raise ValueError('Режим окна не совпадает с типом УП PCB Workshop.')
    if surface and laser:
        raise ValueError('Компенсация Z недоступна с лазером.')
    source=surface.compensate(lines,moves) if surface else enumerate(lines,1)
    result=[(0,'M5'),(0,'G21G17G90G94G54S0')]
    ended=False
    for n,raw in source:
        line=command(raw)
        if not line:
            continue
        if ended:
            raise ValueError(f'Строка {n} после конца программы.')
        for m in re.findall(r'M([+-]?[\d.]+)',line):
            if float(m) not in (2,3,4,5,7,8,9,30):
                raise ValueError(f'Строка {n} — неподдерживаемая M-команда.')
            ended=float(m) in (2,30)
        for s in re.findall(r'S([+-]?[\d.]+)',line):
            if not 0<=float(s)<=maximum:
                raise ValueError(f'Строка {n} — S за пределами $30.')
        if len(result)>1000000:
            raise ValueError('Разбейте задание на части.')
        result.append((n,line))
    if not ended:
        result.append((len(lines),'M5'))
    return result
