"""Parametric visual approximations from BoardView pads and BOM metadata."""
import math
import re
from dataclasses import dataclass,field
from PyQt5.QtCore import Qt,QPointF,QRectF
from PyQt5.QtGui import QColor,QTransform,QPolygonF


@dataclass
class Package:
    ref: str
    side: str
    center: QPointF
    transform: QTransform
    solids: list=field(default_factory=list)
    bounds: QRectF=field(default_factory=QRectF)
    height: float=0

    def box(self,x,y,w,h,z,depth,color,bevel=0):
        a,b=w/2,h/2
        k=min(bevel,a,b)
        corners=[(-a,-b),(a,-b),(a,b),(-a,b)]
        if k:
            corners=[(-a+k,-b),(a-k,-b),(a,-b+k),(a,b-k),
                     (a-k,b),(-a+k,b),(-a,b-k),(-a,-b+k)]
        base=self.transform.map(QPolygonF([QPointF(x+i,y+j) for i,j in corners]))
        self.solids.append((base,z,z+depth,QColor(color)))
        self.bounds=self.bounds.united(base.boundingRect())
        self.height=max(self.height,z+depth)


def package(ref,side,pins,raw,part):
    name=ref.upper()
    footprint=part.get('footprint','').upper()
    through=all(pin.side=='TB' for pin in pins)
    if len(pins)==2:
        a,b=pins
        angle=math.degrees(math.atan2(b.y-a.y,b.x-a.x))
    else:
        try:angle=float(raw.get('rotation') or 0)
        except (ValueError,TypeError):angle=0
        if not math.isfinite(angle):angle=0
    inverse=QTransform().rotate(-angle)
    centers=[inverse.map(QPointF(pin.x,pin.y)) for pin in pins]
    x0,x1=min(p.x() for p in centers),max(p.x() for p in centers)
    y0,y1=min(p.y() for p in centers),max(p.y() for p in centers)
    mid=QPointF((x0+x1)/2,(y0+y1)/2)
    tr=QTransform().rotate(angle).translate(mid.x(),mid.y())
    model=Package(ref,side,tr.map(QPointF()),tr)
    box=model.box
    pads=[p-mid for p in centers]
    dx,dy=x1-x0,y1-y0
    metal='#c4cbd0'
    resin='#30333a'
    if through and (name.startswith(('J','H','P','CN')) or 'HDR' in footprint):
        pitch=min((math.hypot(p.x()-pads[0].x(),p.y()-pads[0].y()) for p in pads[1:]),default=2.54)
        d=max(.7,min(2.5,pitch))
        box(0,0,dx+d,dy+d,0,d,resin,.18)
        for p in pads:
            box(p.x(),p.y(),d*.26,d*.26,d,2.4*d,'#ecc071')
    elif len(pins)==2 and not through:
        # Derive size from the contact spacing when no chip package is specified.
        sizes={'0201':(.6,.3),'0402':(1,.5),'0603':(1.6,.8),'0805':(2,1.25),
               '1206':(3.2,1.6),'1210':(3.2,2.5),'2512':(6.3,3.2)}
        w,h=next((v for k,v in sizes.items() if k in footprint),
                 (max(.3,dx*1.1),min(pin.width for pin in pins)*.94))
        led='LED' in name or 'LED' in footprint
        cap=name.startswith('C')
        color='#efe595' if led else '#c59962' if cap else '#252934'
        z=min(2.4,max(.25,h*(.78 if cap or led else .45)))
        box(0,0,w*.7,h*.96,0,z,color,.05)
        for sign in (-1,1):box(sign*w*.42,0,w*.16,h,0,z,metal,.03)
        if led:box(0,0,w*.36,h*.67,z,.12,'#ffc946',.08)
    elif 'USB' in name or 'USB' in footprint:
        box(0,0,max(2.8,dx*.9),max(2.8,dy*.9),0,2.6,'#a8b3bd',.25)
    else:
        # Leads terminate at the actual pad centers, even on rotated packages.
        w=max(1,dx*.84)
        h=max(1,dy*.84)
        z=3.2 if through else 1.2 if len(pins)>6 else .85
        for pad,pin in zip(pads,pins):
            x,y=pad.x(),pad.y()
            tx=max(-w*.45,min(w*.45,x))
            ty=max(-h*.45,min(h*.45,y))
            d=min(.56,min(pin.width,pin.height)*.68)
            box((x+tx)/2,(y+ty)/2,abs(x-tx)+d,abs(y-ty)+d,0,.24,metal)
        box(0,0,w,h,.14,z,resin,min(.32,w*.08,h*.08))
        box(0,0,w*.94,h*.94,.14+z,.06,'#40434b',.15)
    return model


def build(project):
    parts=project.assembly_parts()
    result={'T':[],'B':[]}
    model=project.connectivity
    if not model:return result
    for ref,ids in model.refs.items():
        part=parts.get(ref,{})
        if part.get('excluded') or re.fullmatch(r'(?:PAD|TP|MH|FID)\d+',ref,re.I):continue
        pins=[model.pins[i] for i in ids]
        if len(pins)<2:continue
        raw=project.raw_parts.get(ref,{})
        side=project.component_side(ref) or next((p.side for p in pins if p.side!='TB'),'T')
        result[side].append(package(ref,side,pins,raw,part))
    return result


def paint(p,models,plane,rise):
    # Far-to-near order in the viewing direction, independent of board side.
    direction=1 if plane.determinant()<=0 else -1
    ordered=sorted(models,key=lambda m:direction*plane.map(m.center).y())
    p.save()
    p.setPen(Qt.NoPen)
    area=QRectF(p.viewport())
    for model in ordered:
        bounds=plane.mapRect(model.bounds)
        extra=rise*model.height
        if not area.intersects(bounds.adjusted(-1,min(0,extra)-1,1,max(0,extra)+1)):continue
        for poly,base,top,color in model.solids:
            face=plane.map(poly)
            face.translate(0,rise*top)
            dy=rise*(base-top)
            if not area.intersects(face.boundingRect().adjusted(-1,min(0,dy)-1,1,max(0,dy)+1)):continue
            if abs(dy)>.15:
                a=face[-1]
                for b in face:
                    dx=b.x()-a.x()
                    if dx>0:
                        light=(b.y()-a.y())/math.hypot(dx,b.y()-a.y())
                        p.setBrush(color.darker(round(148+light*31)))
                        p.drawPolygon(QPolygonF([a,b,b+QPointF(0,dy),a+QPointF(0,dy)]))
                    a=b
            p.setBrush(color)
            p.drawPolygon(face)
    p.restore()
