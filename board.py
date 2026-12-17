"""Vector preview of the EasyEDA Gerber subset used by the LUT exporter."""
import math
import re
from PyQt5.QtCore import Qt, QPointF, QRectF, pyqtSignal, QTimer
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTransform, QPixmap
from PyQt5.QtWidgets import QWidget
from project import route
from cam import mark_path,stroke

COLORS=['#54ddca','#ffba62','#99b5ff','#fa83a9','#c7a2ff','#aff07b','#ffe387','#8bdbff']
def palette(holes):
    return {d:COLORS[i%len(COLORS)] for i,d in enumerate(sorted(set(h.diameter for h in holes)))}


def gerber(text):
    if '%FSLAX45Y45*%' not in text or '%MOMM*%' not in text:
        raise ValueError('Нужен Gerber MM 4.5')
    apertures={}
    aperture=None
    region=False
    clear=False
    result=[]
    path=None
    for raw in text.splitlines():
        s=raw.strip()
        if not s or s.startswith(('G04','%FS','%MO','%AMRoundRect*','G75','M02')):
            continue
        if s in ('%LPC*%','%LPD*%'):
            clear=s=='%LPC*%'
            continue
        m=re.fullmatch(r'%ADD(\d+)(C|O|R|RoundRect),([^*]+)\*%',s)
        if m:
            apertures[m[1]]=(m[2],list(map(float,m[3].split('X'))))
            continue
        m=re.fullmatch(r'(?:G54)?D(\d+)\*',s)
        if m:
            aperture=apertures[m[1]]
            continue
        if s=='G36*':
            region=True
            path=QPainterPath()
            continue
        if s=='G37*':
            result.append((path,0,True,clear))
            region=False
            continue
        m=re.fullmatch(r'(?:G0([123]))?X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*',s)
        if not m:
            raise ValueError('Команда '+s[:35])
        x,y=int(m[2])/1e5,int(m[3])/1e5
        if m[6]=='3':
            kind,values=aperture
            pad=QPainterPath()
            stroke=0
            if kind=='RoundRect':
                stroke,a,b,c,d=values
                pad.moveTo(x+a,y+b)
                for dx,dy in [(c,d),(-a,-b),(-c,-d)]:
                    pad.lineTo(x+dx,y+dy)
                pad.closeSubpath()
            else:
                w,h=values[0],values[-1]
                box=QRectF(x-w/2,y-h/2,w,h)
                if kind=='C':
                    pad.addEllipse(box)
                elif kind=='O':
                    pad.addRoundedRect(box,min(w,h)/2,min(w,h)/2)
                else:
                    pad.addRect(box)
            result.append((pad,stroke,True,clear))
        elif m[6]=='2':
            if not region:
                path=QPainterPath()
                result.append((path,aperture[1][0],False,clear))
            path.moveTo(x,y)
        else:
            if m[1] in ('2','3'):
                i,j=int(m[4])/1e5,int(m[5])/1e5
                cx,cy=path.currentPosition().x()+i,path.currentPosition().y()+j
                radius=math.hypot(i,j)
                start=math.atan2(-j,-i)
                sweep=math.atan2(y-cy,x-cx)-start
                if m[1]=='2' and sweep>=0:
                    sweep-=math.tau
                elif m[1]=='3' and sweep<=0:
                    sweep+=math.tau
                n=max(1,min(5000,math.ceil(abs(sweep)*math.sqrt(radius/.008))))
                for k in range(1,n):
                    t=start+sweep*k/n
                    path.lineTo(cx+radius*math.cos(t),cy+radius*math.sin(t))
            path.lineTo(x,y)
    return result


def segment_distance(p,h):
    if not h.end:
        return math.dist(p,h.start)
    x,y=h.start
    u,v=h.end[0]-x,h.end[1]-y
    t=max(0,min(1,((p[0]-x)*u+(p[1]-y)*v)/(u*u+v*v)))
    return math.dist(p,(x+u*t,y+v*t))


class Board(QWidget):
    textPlaced=pyqtSignal(float,float)
    inspectRequested=pyqtSignal()
    zeroSelected=pyqtSignal(int)
    viaSelected=pyqtSignal(int)
    menuRequested=pyqtSignal(object)
    selection=pyqtSignal()
    status=pyqtSignal(str)
    zoomed=pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumSize(360,300)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.mode=''
        self.mirror=False
        self.blank=False
        self.ruler=[]
        self.draft=None
        self.edit_index=-1
        self.text_pos=None
        self.live=None
        self.cache_key=None
        self.wheel_timer=QTimer(self)
        self.wheel_timer.setSingleShot(True)
        self.wheel_timer.timeout.connect(self.update)
        self.project=None
        self.preview_colors={}
        self.origin=None
        self.moving=False
        self.show_route=False
        self.route_key=None
        self.layer='GTL'
        self.shown=frozenset({'GTL','GTO','DRL','GKO'})
        self.selected=set()
        self.hover=None
        self.fit()

    def load(self,project):
        self.cache_key=None
        self.project=project
        # Centers are fixed across drill edits. Limit marker sizes in tight clusters.
        from connectivity import Grid
        grid=Grid()
        self.via_spacing={}
        for i,h in enumerate(project.holes):
            if h.kind!='via':continue
            x,y=h.center
            self.via_spacing[i]=3.
            for j in grid.query(QRectF(x-3,y-3,6,6)):
                d=math.dist(h.center,project.holes[j].center)
                self.via_spacing[i]=min(self.via_spacing[i],d)
                self.via_spacing[j]=min(self.via_spacing[j],d)
            grid.insert(i,QRectF(x,y,0,0))
        self.layers={}
        self.selected.clear()
        self.hover=None
        self.origin=None
        errors=[]
        for key,text in project.layers.items():
            try:
                self.layers[key]=gerber(text)
            except (TypeError,KeyError,ValueError,AttributeError,IndexError) as e:
                errors.append(f'{key} — {e}')
        self.transparent={key for key,items in self.layers.items() if any(item[3] for item in items)}
        if project.connectivity:
            project.connectivity.trace(self.layers,project.holes)
        if project.probe_error:errors.append(project.probe_error)
        self.fit()
        return errors

    def fit(self):
        self.wheel_timer.stop()
        self.zoom=1
        self.pan=QPointF()
        self.zoomed.emit(100)
        self.update()

    def matrix(self):
        l,b,r,t=self.project.bounds
        w,h=self.project.stock if self.blank else (0,0)
        self.scale=min((self.width()-110)/max(w,r-l),(self.height()-122)/max(h,t-b))*self.zoom
        tr=QTransform()
        tr.translate(self.width()/2+self.pan.x(),self.height()/2+self.pan.y()-3)
        tr.scale(-self.scale if self.mirror else self.scale,-self.scale)
        tr.translate(-(l+r)/2,-(b+t)/2)
        return tr

    def world(self,pos):
        q=self.matrix().inverted()[0].map(QPointF(pos))
        return q.x(),q.y()

    def zoomBy(self,factor,pos=None):
        pos=QPointF(pos) if pos is not None else QRectF(self.rect()).center()
        x,y=self.world(pos)
        self.zoom=min(150,max(.35,self.zoom*factor))
        self.pan+=pos-self.matrix().map(QPointF(x,y))
        self.zoomed.emit(round(self.zoom*100))
        self.update()

    def wheelEvent(self,e):
        self.wheel_timer.start(85)
        self.zoomBy(1.18**(e.angleDelta().y()/120),e.position())

    def hit(self,pos):
        if self.mode=='via':
            pt=self.world(pos)
            distance,i=min(((math.dist(pt,self.project.holes[i].center)*self.scale,i) for i in self.via_spacing),default=(math.inf,None))
            if i is not None and distance<=max(8,self.via_radius(i)+2):return i
            return None
        if 'DRL' not in self.shown or not self.project.holes:return None
        pt=self.world(pos)
        d,i=min((max(0,segment_distance(pt,h)-h.diameter/2),i) for i,h in enumerate(self.project.holes))
        return i if d*self.scale<7 else None

    def snap(self,e):
        return self.measure_point(e.pos(),e.modifiers())

    def measure_point(self,pos,modifiers):
        idx=None if modifiers & Qt.AltModifier else self.hit(pos)
        point=self.project.holes[idx].center if idx is not None else self.world(pos)
        if len(self.ruler)==1 and modifiers & Qt.ShiftModifier:
            x,y=self.ruler[0]
            dx,dy=point[0]-x,point[1]-y
            angle=round(math.atan2(dy,dx)*4/math.pi)*math.pi/4
            c,s=math.cos(angle),math.sin(angle)
            length=dx*c+dy*s
            return x+length*c,y+length*s
        return point

    def update_constraint(self,e,pressed):
        if self.mode=='measure' and e.key()==Qt.Key_Shift and self.live is not None:
            mods=e.modifiers() & ~Qt.ShiftModifier
            self.live=self.measure_point(self.last,mods|Qt.ShiftModifier if pressed else mods)
            self.update()

    def keyPressEvent(self,e):
        if self.mode=='assembly' and e.key()==Qt.Key_Space:
            if not e.isAutoRepeat():
                if e.modifiers()==Qt.ShiftModifier:self.assembly.mark_group()
                elif not e.modifiers():self.assembly.mark()
            e.accept()
            return
        self.update_constraint(e,True)
        super().keyPressEvent(e)

    def keyReleaseEvent(self,e):
        self.update_constraint(e,False)
        super().keyReleaseEvent(e)

    def mousePressEvent(self,e):
        self.setFocus()
        self.dragged=False
        self.origin=e.pos()
        self.last=e.pos()
        self.moving=e.button()!=Qt.LeftButton
        self.hover=None if self.mode in ("inspect","assembly") else self.hit(e.pos())
        if self.moving:
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self,e):
        if self.origin is not None and self.moving:
            if not self.dragged and (self.origin-e.pos()).manhattanLength()<5:return
            self.dragged=True
            self.pan+=QPointF(e.pos()-self.last)
        self.last=e.pos()
        if self.mode=='text':self.text_pos=e.pos()
        if self.mode=='inspect':
            self.inspector.hover=self.inspector.point(e.pos()) if self.origin is None else None
        self.live=self.snap(e) if self.mode=='measure' else None
        x,y=self.project.local(self.world(e.pos()))
        self.hover=self.hit(e.pos()) if self.origin is None and self.mode not in ("inspect","assembly") else None
        msg=f'X {x:8.3f}    Y {y:8.3f} мм'
        if self.mode=='inspect' and self.inspector.hover is not None:
            pin=self.project.connectivity.pins[self.inspector.hover]
            msg+=f'   {pin.name}   {pin.net}'
        if self.hover is not None:
            h=self.project.holes[self.hover]
            msg+=f'     № {self.hover+1}   Ø {h.diameter:g}'
        self.status.emit(msg)
        self.update()

    def mouseDoubleClickEvent(self,e):
        if not self.mode and e.button()==Qt.LeftButton and self.project.connectivity and self.layer in ('GTL','GBL'):
            if self.inspector.point(e.pos()) is not None:
                self.inspectRequested.emit()
        if self.mode=='assembly' and e.button()==Qt.LeftButton:
            self.origin=None
            self.assembly.click(e.pos(),True)
            return
        if self.mode=='inspect' and e.button()==Qt.LeftButton:
            self.origin=None
            self.inspector.click(e.pos(),True)
        else:
            super().mouseDoubleClickEvent(e)

    def leaveEvent(self,e):
        self.text_pos=None
        if self.mode=='inspect':self.inspector.hover=None
        self.hover=None
        self.live=None
        self.status.emit('')
        self.update()

    def mouseReleaseEvent(self,e):
        if self.origin is None:
            return
        pan=self.moving
        start=self.origin
        self.origin=None
        self.moving=False
        self.setCursor(Qt.CrossCursor)
        if pan and e.button()==Qt.RightButton and not self.dragged and (start-e.pos()).manhattanLength()<5:
            self.menuRequested.emit(e.pos())
            return
        if not pan and self.mode:
            i=self.hit(e.pos())
            if self.mode=='text':
                self.text_pos=None
                self.textPlaced.emit(*self.world(e.pos()))
            elif self.mode=='measure':
                if len(self.ruler)>=2:self.ruler=[]
                if (start-e.pos()).manhattanLength()>4 and not self.ruler:
                    anchor=self.hit(start)
                    self.ruler.append(self.project.holes[anchor].center if anchor is not None and not e.modifiers() & Qt.AltModifier else self.world(start))
                self.ruler.append(self.snap(e))
                self.live=None
            elif self.mode=='assembly':
                self.assembly.click(e.pos())
            elif self.mode=='inspect':
                self.inspector.click(e.pos())
            elif self.mode=='zero' and i is not None:
                self.zeroSelected.emit(i)
            elif self.mode=='via' and i is not None and self.project.holes[i].kind=='via':
                self.viaSelected.emit(i)
            self.update()
            return
        if not pan and 'DRL' in self.shown:
            if (start-e.pos()).manhattanLength()>4:
                rect=QRectF(start,e.pos()).normalized()
                tr=self.matrix()
                ids={i for i,h in enumerate(self.project.holes) if rect.contains(tr.map(QPointF(*h.center)))}
            else:
                i=self.hit(e.pos())
                ids=set() if i is None else {i}
            if e.modifiers() & (Qt.ControlModifier|Qt.ShiftModifier):
                self.selected^=ids
            else:
                self.selected=ids
            self.selection.emit()
        self.update()

    def paintEvent(self,e):
        p=QPainter(self)
        if not self.project:return
        inspector=self.inspector
        key=(self.size(),self.devicePixelRatioF(),self.layer,self.zoom,self.mode,self.mirror,
             self.blank,self.project.stock,self.project.origin,id(self.project.holes),self.project.overlap,
             self.shown,self.view_color('mask'),self.view_color('silk'),self.project.job['serial'],self.project.name,self.project.job['marks'],
             self.show_route,frozenset(self.selected),
             inspector.active,inspector.net,inspector.ref,inspector.labels.isChecked(),inspector.traces.isChecked())
        margin=160
        # While the wheel is moving, transform the last frame around the cursor.
        # Always repaint the vector geometry after the gesture.
        if (self.wheel_timer.isActive() and self.cache_key and key[:3]==self.cache_key[:3]
                and key[4:]==self.cache_key[4:] and .72<self.zoom/self.cache_key[3]<1.65):
            p.fillRect(self.rect(),QColor('#10171e'))
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setTransform(self.cached_matrix.inverted()[0]*self.matrix())
            p.drawPixmap(QPointF(-margin,-margin),self.frame)
            return
        if key!=self.cache_key or (self.pan-self.cached_pan).manhattanLength()>margin:
            ratio=self.devicePixelRatioF()
            self.frame=QPixmap(round((self.width()+2*margin)*ratio),round((self.height()+2*margin)*ratio))
            self.frame.setDevicePixelRatio(ratio)
            self.frame.fill(QColor('#10171e'))
            canvas=QPainter(self.frame)
            canvas.translate(margin,margin)
            self.viewport=QRectF(self.rect()).adjusted(-margin,-margin,margin,margin)
            self.paint_frame(canvas)
            canvas.end()
            self.cached_matrix=self.matrix()
            self.cached_pan=QPointF(self.pan)
            self.cache_key=key
        p.drawPixmap(self.pan-self.cached_pan-QPointF(margin,margin),self.frame)
        self.paint_overlay(p)

    def paint_vector(self,p):
        old_viewport=getattr(self,'viewport',None)
        old_visible=getattr(self,'visible',None)
        self.viewport=QRectF(self.rect())
        try:
            p.fillRect(self.viewport,QColor('#10171e'))
            self.paint_frame(p)
            self.paint_overlay(p)
        finally:
            self.viewport=old_viewport
            self.visible=old_visible

    def via_radius(self,i):
        drill=self.project.holes[i].diameter*self.scale/2
        return max(4.,min(9.,self.scale*self.via_spacing[i]*.47),drill+1.5)

    def paint_vias(self,p,tr):
        # Keep the expensive Gerber frame cached when a solder joint is marked.
        p.fillRect(self.rect(),QColor(4,11,18,176))
        for done in (True,False):
            ink=QColor('#65e9bb' if done else '#ffc34c')
            for i in self.via_spacing:
                if (i in self.project.soldered)!=done:continue
                q=tr.map(QPointF(*self.project.holes[i].center))
                r=self.via_radius(i)
                if not QRectF(self.rect()).adjusted(-r-6,-r-6,r+6,r+6).contains(q):continue
                p.setPen(QPen(QColor('#06121c'),2))
                p.setBrush(QColor('#103932') if done else ink)
                p.drawEllipse(q,r,r)
                p.setPen(Qt.NoPen)
                if done:
                    p.setPen(QPen(ink,2,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(q,r-.8,r-.8)
                    k=min(10.,r)
                    p.drawLine(q+QPointF(-.5*k,0),q+QPointF(-.13*k,.34*k))
                    p.drawLine(q+QPointF(-.13*k,.34*k),q+QPointF(.51*k,-.38*k))
                else:
                    p.setBrush(QColor('#251b0d'))
                    p.drawEllipse(q,r*.44,r*.44)
        if self.hover in self.via_spacing:
            h=self.project.holes[self.hover]
            q=tr.map(QPointF(*h.center))
            r=self.via_radius(self.hover)+3
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#ffffff'),1.8))
            p.drawEllipse(q,r,r)

    def paint_overlay(self,p):
        tr=self.matrix()
        p.setRenderHint(QPainter.Antialiasing)
        if self.mode=='inspect':
            self.inspector.paint_hover(p,tr)
            return
        if self.mode=='assembly':return
        if self.mode=='via':
            self.paint_vias(p,tr)
            return
        if self.mode=='text':
            p.setTransform(tr)
            if 0<=self.edit_index<len(self.project.job['marks']):
                selected=mark_path(self.project.job,self.project.job['marks'][self.edit_index])
                p.setPen(QPen(QColor('#60dfc1'),1/self.scale,Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(selected.boundingRect().adjusted(-.2,-.2,.2,.2))
            if self.text_pos is not None and self.draft is not None and not self.moving:
                preview=self.draft.translated(*self.world(self.text_pos))
                p.fillPath(preview,QColor('#77ffe1' if self.text_edge.contains(preview) else '#ff6178'))
            return
        if 'DRL' in self.shown and self.hover is not None and self.hover not in self.selected:
            h=self.project.holes[self.hover]
            p.save()
            p.setTransform(tr)
            p.setPen(QPen(QColor('#9feaff'),1.8/self.scale))
            p.setBrush(Qt.NoBrush)
            width=max(h.diameter,5/self.scale)+5/self.scale
            a=QPointF(*h.start)
            if h.end:
                p.translate(a)
                p.rotate(math.degrees(math.atan2(h.end[1]-h.start[1],h.end[0]-h.start[0])))
                p.drawRoundedRect(QRectF(-width/2,-width/2,math.dist(h.start,h.end)+width,width),width/2,width/2)
            else:p.drawEllipse(a,width/2,width/2)
            p.restore()
        self.overlay(p,tr)

    def view_color(self,key):
        return self.preview_colors.get(key,self.project.job[key])

    def layer_color(self,key):
        if key in ('GTO','GBO'):return self.view_color('silk')
        return {'GTL':'#bb9958','GBL':'#7daed2','GTS':'#89d8b8','GBS':'#b192ea',
                'GKO':'#6cb8a3','DRL':'#54ddca'}[key]

    def paint_layer(self,p,key,visible,background,overlay):
        color=QColor(self.layer_color(key))
        if self.mode in ('inspect','assembly') and key in ('GTL','GBL'):
            color=QColor('#35665b' if key=='GTL' else '#394f67')
        # Clear polarity must erase only this Gerber, preserving lower layers.
        isolated=overlay and key in self.transparent
        items=self.layers.get(key,())
        vector=isolated and not isinstance(p.device(),QPixmap)
        if vector:
            # Clip earlier ink by subsequent clear apertures without rasterizing.
            p.save()
            items=reversed(items)
            isolated=False
        if isolated:
            image=QPixmap(self.frame.size())
            image.setDevicePixelRatio(self.frame.devicePixelRatioF())
            image.fill(Qt.transparent)
            target=QPainter(image)
            target.setRenderHint(QPainter.Antialiasing)
            target.setTransform(p.transform())
        else:target=p
        for path,width,fill,clear in items:
            if self.zoom>1.3 and not path.boundingRect().adjusted(-width,-width,width,width).intersects(visible):continue
            if vector and clear:
                area=path if fill else QPainterPath()
                if width:area=area.united(stroke(path,width))
                clip=QPainterPath()
                clip.addRect(visible)
                p.setClipPath(clip.subtracted(area),Qt.IntersectClip)
                continue
            if isolated:
                target.setCompositionMode(QPainter.CompositionMode_Clear if clear else QPainter.CompositionMode_SourceOver)
            ink=background if clear else color
            target.setPen(QPen(ink,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin) if width else Qt.NoPen)
            target.setBrush(ink if fill else Qt.NoBrush)
            target.drawPath(path)
        if vector:p.restore()
        if isolated:
            target.end()
            p.save()
            p.resetTransform()
            p.drawPixmap(0,0,image)
            p.restore()
        if key in ('GTO','GBO'):
            for mark in self.project.job['marks']:
                if mark[0]==key[1]:p.fillPath(mark_path(self.project.job,mark),color)

    def paint_frame(self,p):
        l,b,r,t=self.project.bounds
        tr=self.matrix()
        z=self.scale
        rect=tr.mapRect(QRectF(l,b,r-l,t-b))
        p.setPen(QColor('#1e2932'))
        grid=z*5
        while grid<22: grid*=2
        while grid>65: grid/=2
        for axis,size in enumerate((self.width(),self.height())):
            a=(rect.x() if axis==0 else rect.y())%grid
            while a>self.viewport.left():a-=grid
            while a<size-self.viewport.left():
                if axis==0: p.drawLine(round(a),int(self.viewport.top()),round(a),int(self.viewport.bottom()))
                else: p.drawLine(int(self.viewport.left()),round(a),int(self.viewport.right()),round(a))
                a+=grid
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(QFont('DejaVu Sans Mono',9))
        p.setPen(QColor('#718797'))
        if self.blank:
            w,h=self.project.stock
            stock=tr.mapRect(QRectF((l+r-w)/2,(b+t-h)/2,w,h))
            p.setBrush(QColor(192,147,94,32))
            p.setPen(QPen(QColor('#dea970'),1,Qt.DashLine))
            p.drawRect(stock)
            p.setBrush(Qt.NoBrush)
        if self.zoom<=1.12:
            x,y=rect.x(),rect.y()
            for u in [x,rect.right()]:
                p.drawLine(QPointF(u,y-11),QPointF(u,y-21))
            for v in [y,rect.bottom()]:
                p.drawLine(QPointF(x-11,v),QPointF(x-21,v))
            p.drawLine(QPointF(x,y-16),QPointF(rect.right(),y-16))
            p.drawLine(QPointF(x-16,y),QPointF(x-16,rect.bottom()))
            for cx,cy,size,angle in [(rect.center().x(),y-16,r-l,0),(x-16,rect.center().y(),t-b,-90)]:
                p.save()
                p.translate(cx,cy)
                p.rotate(angle)
                label=QRectF(-41,-10,82,20)
                p.fillRect(label,QColor('#10171e'))
                p.setPen(QColor('#acc0cb'))
                p.drawText(label,Qt.AlignCenter,('≈ ' if self.project.estimated else '')+f'{size:g} мм')
                p.restore()
        bg=QColor(self.view_color('mask'))
        edge=getattr(self,'text_edge',None)
        if edge is None:p.fillRect(rect,bg)
        else:p.fillPath(tr.map(edge),bg)
        p.save()
        p.setTransform(tr,True)
        visible=tr.inverted()[0].mapRect(self.viewport)
        self.visible=visible
        inspect=self.mode=='inspect'
        assembly=self.mode=='assembly'
        if inspect or assembly:
            self.paint_layer(p,self.layer,visible,bg,False)
            if assembly:
                p.save()
                p.setOpacity(.64)
                self.paint_layer(p,self.layer[:2]+'O',visible,bg,True)
                p.restore()
        else:
            sides='TB' if self.layer in ('GBL','GBS') else 'BT'
            painted=False
            for kind in 'LSO':
                for side in sides:
                    key='G'+side+kind
                    if key not in self.shown:continue
                    p.save()
                    if kind=='L' and painted and key not in self.transparent:p.setOpacity(.72)
                    self.paint_layer(p,key,visible,bg,painted)
                    p.restore()
                    painted=True
        p.setBrush(Qt.NoBrush)
        if inspect or assembly or 'GKO' in self.shown:
            p.setPen(QPen(QColor(self.layer_color('GKO')),1/z))
            if self.layers.get('GKO'):
                for path,*_ in self.layers['GKO']:p.drawPath(path)
            else:p.drawRect(QRectF(l,b,r-l,t-b))
        if assembly:
            p.restore()
            self.assembly.paint(p,tr)
            return
        if self.mode=='inspect':
            p.restore()
            self.inspector.paint(p,tr)
            return
        if self.mode=='via':
            if 'DRL' in self.shown:
                p.setBrush(QColor('#0b1821'))
                for h in self.project.holes:
                    if h.kind=='via':continue
                    p.setPen(QPen(QColor('#8a9eae'),max(h.diameter,3/z),Qt.SolidLine,Qt.RoundCap))
                    if h.end:p.drawLine(QPointF(*h.start),QPointF(*h.end))
                    else:p.drawPoint(QPointF(*h.start))
            p.restore()
            return
        if 'DRL' not in self.shown:
            p.restore()
            return
        colors=palette(self.project.holes)
        if self.show_route:
            if self.route_key!=(self.project.holes,self.project.overlap):
                self.routes={d:route(items) for d,items in self.project.groups().items()}
                self.route_key=(self.project.holes,self.project.overlap)
            for d,pts in self.routes.items():
                path=QPainterPath()
                path.moveTo(*pts[0])
                for pt in pts[1:]: path.lineTo(*pt)
                p.setPen(QPen(QColor(colors[d]),1.25/z,Qt.DashLine))
                p.drawPath(path)
        for i,h in enumerate(self.project.holes):
            if not h.end and not visible.adjusted(-h.diameter,-h.diameter,h.diameter,h.diameter).contains(*h.start):continue
            color=QColor(colors[h.diameter] if h.enabled else '#62717a')
            a,c=QPointF(*h.start),QPointF(*(h.end or h.start))
            width=max(h.diameter,5/z)
            def stroke(d,ink):
                p.setPen(QPen(ink,d,Qt.SolidLine,Qt.RoundCap))
                if h.end: p.drawLine(a,c)
                else: p.drawPoint(a)
            if i in self.selected:
                stroke(width+10/z,QColor('#0a1922'))
                stroke(width+7/z,QColor('#ffffff'))
            stroke(width+2/z,QColor('#0c171c'))
            stroke(width,color)
            stroke(width-min(width*.48,3.8/z),QColor('#071519'))
            if not h.enabled:
                p.setPen(QPen(QColor('#ff8585'),1.8/z))
                v=QPointF(width*.45,width*.45)
                p.drawLine(a-v,c+v)
            if h.end and z*h.diameter>13:
                p.setPen(QPen(color,3/z,Qt.SolidLine,Qt.RoundCap))
                for q in h.points(self.project.overlap): p.drawPoint(QPointF(*q))
        p.restore()
        if self.project.origin is not None:
            pos=tr.map(QPointF(*self.project.zero))
            p.setPen(QPen(QColor('#fff2a1'),1.6))
            for axis in (QPointF(17,0),QPointF(0,17)):
                p.drawLine(pos-axis,pos+axis)
            p.drawText(pos+QPointF(10,17),'XY')
    def overlay(self,p,tr):
        p.setFont(QFont('DejaVu Sans Mono',9))
        if self.mode=='measure' and self.ruler:
            a=self.ruler[0]
            b=self.ruler[1] if len(self.ruler)>1 else self.live or a
            u,v=tr.map(QPointF(*a)),tr.map(QPointF(*b))
            p.setPen(QPen(QColor('#0d1e26'),4))
            p.drawLine(u,v)
            p.setPen(QPen(QColor('#fdde81'),2))
            p.drawLine(u,v)
            p.setBrush(QColor('#14242c'))
            for pt in (u,v):p.drawEllipse(pt,4,4)
            box=QRectF(self.width()/2-170,8,340,28)
            p.drawRoundedRect(box,5,5)
            p.drawText(box,Qt.AlignCenter,f'{math.dist(a,b):.3f} мм   ΔX {b[0]-a[0]:+.3f}   ΔY {b[1]-a[1]:+.3f}')
        if 'DRL' in self.shown and len(self.selected)==2 and not self.mode:
            for i in self.selected:
                pos=tr.map(QPointF(*self.project.holes[i].center))
                tag=QRectF(pos.x()+10,pos.y()-28,55,21)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor('#ebfff8'))
                p.drawRoundedRect(tag,4,4)
                p.setPen(QColor('#10272a'))
                p.drawText(tag,Qt.AlignCenter,f'№{i+1}')
        if self.origin is not None and not self.moving and not self.mode:
            p.setPen(QColor('#65e7d0'))
            p.setBrush(QColor(80,230,200,40))
            p.drawRect(QRectF(self.origin,self.last).normalized())
