"""Plan-view metric DXF with separate layers. No tool compensation."""
import math
import re


def dxf(project, holes=True, stock=False):
    data=[]
    def record(*pairs):
        for item in pairs:
            data.append(f'{item:.6f}' if isinstance(item,float) else str(item))

    def line(layer,a,b):
        x,y=project.local(a)
        u,v=project.local(b)
        record(0,'LINE',8,layer,10,x,20,y,11,u,21,v)

    def circle(layer,c,r):
        x,y=project.local(c)
        record(0,'CIRCLE',8,layer,10,x,20,y,40,r)

    def arc(layer,c,r,angle1,angle2):
        x,y=project.local(c)
        record(0,'ARC',8,layer,10,x,20,y,40,r,50,angle1%360.,51,angle2%360.)

    def angle(p,c):
        return math.degrees(math.atan2(p[1]-c[1],p[0]-c[0]))

    record(0,'SECTION',2,'HEADER',9,'$ACADVER',1,'AC1015',9,'$INSUNITS',70,4,0,'ENDSEC',
           0,'SECTION',2,'TABLES',0,'TABLE',2,'LAYER',5,'10',100,'AcDbSymbolTable',70,4)
    for name,color in [('OUTLINE',7),('DRILL',4),('SLOTS',2),('STOCK',3)]:
        record(0,'LAYER',2,name,70,0,62,color,6,'CONTINUOUS')
    record(0,'ENDTAB',0,'ENDSEC',0,'SECTION',2,'ENTITIES')
    text=project.layers.get('GKO','')
    transforms=getattr(project,'transforms',[None])
    def mapped(tr,pt):
        if tr is None:return pt
        return tr.map(float(pt[0]),float(pt[1]))

    entities=0
    if text:
        if '%MOMM*%' not in text or '%FSLAX45Y45*%' not in text:
            raise ValueError('Контур должен быть в формате Gerber MM 4.5')
        prev=None
        for raw in text.splitlines():
            s=raw.strip()
            if not s or s.startswith(('G04','%FS','%MO','%ADD','G75','M02','G54D','%LPD')) or re.fullmatch(r'D\d+\*',s):
                continue
            m=re.fullmatch(r'(?:G0([123]))?X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([12])\*',s)
            if not m:
                raise ValueError('Неизвестный элемент контура '+s[:40])
            p=int(m[2])/1e5,int(m[3])/1e5
            if m[6]=='1':
                if prev is None:
                    raise ValueError('Нет начала контура')
                if m[1] in ('2','3'):
                    c=prev[0]+int(m[4])/1e5,prev[1]+int(m[5])/1e5
                    radius=math.dist(c,prev)
                    if prev==p:
                        for tr in transforms:circle('OUTLINE',mapped(tr,c),radius)
                    else:
                        a,b=(prev,p) if m[1]=='3' else (p,prev)
                        for tr in transforms:
                            center=mapped(tr,c)
                            arc('OUTLINE',center,radius,angle(mapped(tr,a),center),angle(mapped(tr,b),center))
                else:
                    for tr in transforms:line('OUTLINE',mapped(tr,prev),mapped(tr,p))
                entities+=1
            prev=p
    if stock:
        l,b,r,t=project.bounds
        w,h=project.stock
        x,y=(l+r-w)/2,(b+t-h)/2
        corners=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
        for a,b in zip(corners,corners[1:]+corners[:1]):
            line('STOCK',a,b)
        entities+=4
    if holes:
        from project import contour_slots
        outlines=[(mapped(tr,k.start),mapped(tr,k.end)) for k in contour_slots(text) for tr in transforms]
        for hole in project.holes:
            if not hole.enabled:
                continue
            a,b=hole.start,hole.end
            r=hole.diameter/2
            if not b:
                circle('DRILL',a,r)
            else:
                if any(min(math.dist(a,u)+math.dist(b,v),math.dist(a,v)+math.dist(b,u))<.001 for u,v in outlines):
                    continue
                theta=angle(b,a)
                u,v=-math.sin(math.radians(theta))*r,math.cos(math.radians(theta))*r
                for sign in (-1,1):
                    line('SLOTS',(a[0]+sign*u,a[1]+sign*v),(b[0]+sign*u,b[1]+sign*v))
                arc('SLOTS',a,r,theta+90,theta+270)
                arc('SLOTS',b,r,theta-90,theta+90)
            entities+=1
    if not entities:
        raise ValueError('Нет геометрии для DXF. Выберите сверловку или заготовку.')
    record(0,'ENDSEC',0,'EOF')
    return ('\r\n'.join(data)+'\r\n').encode('ascii')
