"""Orthographic PCB preview built from the project Gerbers and drill geometry."""
import math
from PyQt5.QtCore import Qt,QPointF,QRectF,QSignalBlocker
from PyQt5.QtGui import (QColor,QImage,QPainter,QPainterPath,QPen,QTransform,
                         QLinearGradient,QRadialGradient,QIcon,QPixmap)
from PyQt5.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QFrame,QShortcut,QCheckBox,QComboBox
import cam
import packages3d
from dialogs import button,label
from orbit import OrbitView
from toolbar import icon


THICKNESS=1.6
FINISHES={
    'mask':[('Зелёная','#11624c'),('Синяя','#174b91'),('Красная','#a12732'),
            ('Чёрная','#22252a'),('Белая','#e2e4de'),('Фиолетовая','#60377d'),
            ('Жёлтая','#d3a127')],
    'silk':[('Белая','#f4f6e8'),('Чёрная','#181b20'),('Жёлтая','#ffe36a')]
}


def swatch(value):
    pix=QPixmap(18,18)
    pix.fill(QColor(value))
    return QIcon(pix)



def drill_geometry(holes):
    cuts=QPainterPath()
    cuts.setFillRule(Qt.WindingFill)
    for h in holes:
        if not h.enabled:continue
        if h.end and h.end!=h.start:
            cuts.addPath(cam.stroke(cam.segment(h.start,h.end),h.diameter))
        else:cuts.addPath(cam.circle(h.start,h.diameter))
    return cuts


def surface(board,side,edge,cuts):
    """Composite each Gerber in isolation, including its negative apertures."""
    rect=edge.boundingRect()
    density=min(50,2400/max(rect.width(),rect.height()))
    w,h=[max(1,math.ceil(density*x)) for x in (rect.width(),rect.height())]
    tr=QTransform().scale(w/rect.width(),h/rect.height()).translate(-rect.x(),-rect.y())
    def image():
        img=QImage(w,h,QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        return img
    def layer(items,color):
        img=image()
        painter=QPainter(img)
        painter.setTransform(tr)
        painter.setRenderHint(QPainter.Antialiasing)
        try:
            for path,width,fill,clear in items:
                painter.setCompositionMode(QPainter.CompositionMode_Clear if clear else QPainter.CompositionMode_SourceOver)
                painter.setBrush(color if fill else Qt.NoBrush)
                painter.setPen(QPen(color,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin) if width else Qt.NoPen)
                painter.drawPath(path)
        finally:painter.end()
        return img

    key='G'+side
    mask=QColor(board.view_color('mask'))
    metal=QLinearGradient(rect.topLeft(),rect.bottomRight())
    for pos,c in [(0,'#bf8845'),(.33,'#f8dc95'),(.67,'#d7a259'),(1,'#ffe9b7')]:
        metal.setColorAt(pos,QColor(c))
    copper=layer(board.layers.get(key+'L',()),mask.lighter(137))
    openings=board.layers.get(key+'S')
    if openings is not None:
        try:openings=cam.artwork(board.project,board.layers,side,'S')
        except ValueError:pass
    silk=list(board.layers.get(key+'O',()))
    job=board.project.job
    silk.extend((cam.mark_path(job,m),0,True,False) for m in job['marks'] if m[0]==side)
    face=image()
    p=QPainter(face)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.setTransform(tr)
        p.setClipPath(edge)
        p.fillPath(edge,mask)
        p.resetTransform()
        p.drawImage(0,0,copper)
        exposed=layer(openings,Qt.white) if openings is not None else copper.copy()
        q=QPainter(exposed)
        q.setCompositionMode(QPainter.CompositionMode_SourceIn)
        q.setTransform(tr)
        q.fillRect(rect,metal)
        q.resetTransform()
        if openings is not None and key+'L' in board.layers:
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.drawImage(0,0,copper)
        q.end()
        p.drawImage(0,0,exposed)
        p.drawImage(0,0,layer(silk,QColor(board.view_color('silk'))))
        p.setTransform(tr)
        light=QLinearGradient(rect.topLeft(),rect.bottomRight())
        light.setColorAt(0,QColor(255,255,255,30))
        light.setColorAt(.5,QColor(255,255,255,0))
        light.setColorAt(1,QColor(0,0,0,42))
        p.fillRect(rect,light)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.fillPath(cuts,Qt.black)
    finally:p.end()
    return face


class PCBView(OrbitView):
    def __init__(self):
        super().__init__()
        self.models={'T':[],'B':[]}
        self.populated=True
        self.faces={}
        self.reduced={}
        self.setFocusPolicy(Qt.StrongFocus)

    def release(self):
        self.models={'T':[],'B':[]}
        self.faces.clear()
        self.reduced.clear()
        self.drag=None
        self.setCursor(Qt.CrossCursor)

    def load(self,board):
        self.release()
        edge=board.text_edge
        self.approximate=edge is None or edge.boundingRect().isEmpty()
        if self.approximate:
            l,b,r,t=board.project.bounds
            edge=QPainterPath()
            edge.addRect(QRectF(l,b,max(.1,r-l),max(.1,t-b)))
        self.bounds=edge.boundingRect()
        self.edge=edge
        self.cuts=drill_geometry(board.project.holes)
        self.models=packages3d.build(board.project)
        self.recolor(board)
        self.preset('bottom' if board.layer in ('GBL','GBS') else 'top')

    def recolor(self,board):
        self.reduced.clear()
        for side in 'TB':self.faces[side]=surface(board,side,self.edge,self.cuts)
        self.update()

    def preset(self,side):
        self.yaw,self.pitch={'top':(-.4,.94),'bottom':(math.pi-.4,-.94),
                             'front':(0,math.pi/2),'back':(math.pi,-math.pi/2),
                             'edge':(0,0)}[side]
        self.fit()

    def fit(self):
        plane,_=self.projection()
        dz=THICKNESS*abs(math.cos(self.pitch))/2
        self.extent=plane.mapRect(self.bounds).adjusted(0,-dz,0,dz)
        if self.populated:
            for side,models in self.models.items():
                sign=1 if side=='T' else -1
                for m in models:
                    rect=plane.mapRect(m.bounds)
                    rect.translate(0,sign*dz)
                    offset=sign*m.height*math.cos(self.pitch)
                    self.extent=self.extent.united(rect.adjusted(-.01,min(0,offset),.01,max(0,offset)))
        super().fit()

    def paintEvent(self,event):
        p=QPainter(self)
        bg=QRadialGradient(QPointF(self.rect().center()),max(self.width(),self.height())*.7)
        bg.setColorAt(0,QColor('#273d4c'))
        bg.setColorAt(1,QColor('#0d151e'))
        p.fillRect(self.rect(),bg)
        if not self.faces:return
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        plane,_=self.projection()
        screen,scale=self.screen_transform(self.extent)
        top=self.pitch>=0
        side='T' if top else 'B'
        height=THICKNESS*math.cos(self.pitch)*scale
        near=plane*screen*QTransform.fromTranslate(0,-height/2 if top else height/2)
        delta=QPointF(0,height if top else -height)
        rise=height/THICKNESS
        if self.populated and height>.01:
            far=near*QTransform.fromTranslate(0,delta.y())
            packages3d.paint(p,self.models['B' if top else 'T'],far,rise if top else -rise)
        outline=near.map(self.edge)
        if height>.01:
            # Extrude every contour, including the internal routed windows.
            walls=QPainterPath()
            walls.setFillRule(Qt.WindingFill)
            for poly in outline.toSubpathPolygons():
                for a,b in zip(poly,poly[1:]):
                    if a.x()==b.x():continue
                    if a.x()>b.x():a,b=b,a
                    walls.moveTo(a)
                    walls.lineTo(b)
                    walls.lineTo(b+delta)
                    walls.lineTo(a+delta)
                    walls.closeSubpath()
            shade=QLinearGradient(outline.boundingRect().topLeft(),outline.boundingRect().bottomRight())
            shade.setColorAt(0,QColor('#a89458'))
            shade.setColorAt(.55,QColor('#716639'))
            shade.setColorAt(1,QColor('#454728'))
            p.fillPath(walls,shade)
            # A bore is visible only where the near and far openings diverge.
            if near.isInvertible():
                holes=near.map(self.cuts)
                p.save()
                p.setClipPath(outline)
                p.setClipPath(holes,Qt.IntersectClip)
                bore=QPainterPath()
                bore.addRect(QRectF(self.rect()))
                bore.addPath(holes.translated(delta))
                p.fillPath(bore,QColor('#533d27'))
                p.restore()
        if near.isInvertible():
            p.setTransform(near)
            face=self.faces[side]
            # Filter fine tracks before minification to avoid shimmer during rotation.
            pixels=self.bounds.width()*scale*self.devicePixelRatioF()
            if pixels<face.width()*.55:
                if side not in self.reduced:
                    self.reduced[side]=face.scaled(max(1,face.width()//2),max(1,face.height()//2),
                                                   Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
                face=self.reduced[side]
            p.drawImage(self.bounds,face)
            p.resetTransform()
            p.setPen(QPen(QColor(220,243,210,90),.8))
            p.drawPath(outline)
        if self.populated:
            packages3d.paint(p,self.models[side],near,-rise if top else rise)
        self.axes(p)
        p.setPen(QColor('#a9c5d5'))
        name=('ВЕРХ  ·  TOP' if top else 'НИЗ  ·  BOTTOM') if abs(self.pitch)>.001 else 'ТОРЕЦ'
        p.drawText(20,29,name)
        p.drawText(self.rect().adjusted(0,13,-20,0),Qt.AlignRight|Qt.AlignTop,f'{self.zoom*100:.0f} %')


class Preview(QWidget):
    def __init__(self,window):
        super().__init__()
        self.workshop=window
        self.view=PCBView()
        col=QVBoxLayout(self)
        col.setContentsMargins(0,0,0,0)
        col.setSpacing(0)
        head=QFrame()
        head.setObjectName('header')
        row=QHBoxLayout(head)
        back=button('Вернуться в 2D',window.close_3d,'light')
        back.setIcon(icon('arrow-left-right'))
        row.addWidget(back)
        self.name=label('','project')
        self.name.setTextFormat(Qt.PlainText)
        self.name.setMaximumWidth(195)
        row.addWidget(self.name)
        row.addStretch()
        for key,text in [('top','3D сверху'),('bottom','3D снизу'),('front','Верх'),('back','Низ'),('edge','Торец')]:
            row.addWidget(button(text,lambda _,k=key:self.view.preset(k),'tab'))
        row.addStretch()
        row.addWidget(button('Вписать',self.view.fit,'light'))
        col.addWidget(head)
        options=QFrame()
        options.setObjectName('bar')
        row=QHBoxLayout(options)
        self.components=QCheckBox('Компоненты')
        self.components.toggled.connect(self.toggle_parts)
        row.addWidget(self.components)
        self.summary=label('','muted')
        row.addWidget(self.summary)
        row.addStretch()
        self.colors={}
        for key,title in [('mask','Маска'),('silk','Шелкография')]:
            row.addWidget(label(title,'muted'))
            combo=QComboBox()
            combo.setAccessibleName(title)
            combo.setMinimumWidth(146)
            for name,value in FINISHES[key]:combo.addItem(swatch(value),name,value)
            combo.currentIndexChanged.connect(lambda _,k=key:self.apply_color(k))
            self.colors[key]=combo
            row.addWidget(combo)
        col.addWidget(options)
        col.addWidget(self.view,1)
        footer=QFrame()
        footer.setObjectName('foot')
        row=QHBoxLayout(footer)
        self.size=label('','mono')
        row.addWidget(self.size)
        row.addStretch()
        row.addWidget(label('ЛКМ — вращение    ПКМ — сдвиг    Колесо — масштаб    Esc — назад','muted'))
        col.addWidget(footer)
        QShortcut('F',self,activated=self.view.fit,context=Qt.WidgetWithChildrenShortcut)

    def load(self,board):
        show=self.workshop.prefs.db.value('view3d/components',True,type=bool)
        self.view.populated=show
        self.view.load(board)
        count=sum(map(len,self.view.models.values()))
        self.components.setEnabled(bool(count))
        with QSignalBlocker(self.components):self.components.setChecked(show and bool(count))
        self.summary.setText(f'Условные модели · {count}' if count else 'Нет данных для корпусов')
        self.sync_colors()
        self.update_title()
        r=self.view.bounds
        note='   ·   Примерный контур' if self.view.approximate else ''
        self.size.setText(f'{r.width():g} × {r.height():g} × 1,6 мм'+note)

    def update_title(self):
        w=self.workshop
        self.name.setText(w.project.name+(' *' if w.dirty else ''))

    def toggle_parts(self,show):
        self.workshop.prefs.db.setValue('view3d/components',show)
        self.view.populated=show
        self.view.update()

    def sync_colors(self):
        for key,combo in self.colors.items():
            value=self.workshop.board.view_color(key)
            with QSignalBlocker(combo):
                if combo.count()>len(FINISHES[key]):combo.removeItem(len(FINISHES[key]))
                if combo.findData(value)<0:combo.addItem(swatch(value),'Из проекта',value)
                combo.setCurrentIndex(combo.findData(value))

    def apply_color(self,key):
        w=self.workshop
        color=self.colors[key].currentData()
        if not color or not w.project or color==w.project.job[key]:return
        w.change(job=dict(w.project.job,**{key:color}))
        self.view.recolor(w.board)
        self.update_title()
