"""Non-destructive, rectangular single-design panels in stock coordinates."""
from copy import copy
from dataclasses import replace
from types import SimpleNamespace
import json
import math
import sqlite3
from PyQt5.QtCore import Qt,QPointF,QRectF,QTimer
from PyQt5.QtGui import QTransform,QPen,QColor,QPainterPath
from PyQt5.QtWidgets import (QDialog,QHBoxLayout,QVBoxLayout,QFormLayout,QSpinBox,
                             QDoubleSpinBox,QComboBox,QWidget)
from dialogs import button,label,Export,DxfDialog
from fabrication import Fabrication,Canvas,SIDES
import cam
import storage


def dimensions(box,v):
    w,h=box.width(),box.height()
    if v['turn']:w,h=h,w
    nx,ny,g=v['cols'],v['rows'],v['gap']
    return w,h,nx*w+(nx-1)*g,ny*h+(ny-1)*g


def fit(box,v):
    def option(turn):
        w,h,*_=dimensions(box,dict(v,turn=turn))
        def count(length,size):
            return max(0,min(100,math.floor((length-2*v['margin']+v['gap']+1e-8)/(size+v['gap']))))
        x,y=count(v['width'],w),count(v['height'],h)
        return max(((i*min(y,100//i),turn,i,min(y,100//i)) for i in range(1,x+1)),default=(0,turn,0,0))
    return max((option(v['turn']),option(1-v['turn'])),key=lambda a:a[0])


def check_numbers(p,count):
    if not p.run or not any('{id' in m[3] for m in p.job['marks']):return
    with storage.database(p.path) as db:
        records=db.execute('SELECT id,revision,state FROM runs WHERE id>=? AND id<? ORDER BY id',
                           (p.run,p.run+count)).fetchall()
    if len(records)!=count or any(rev!=p.revision or json.loads(state)['job'].get('batch')!=p.job.get('batch')
                                  for _,rev,state in records):
        raise ValueError('Для маркировки нужны последовательные номера одной партии. Откройте её первый экземпляр.')


def crop_layers(layers,box):
    # Gerbers can contain legends outside the board. Never let them reach a neighbour.
    clip=QPainterPath()
    clip.addRect(box)
    bounded={}
    for key,items in layers.items():
        if key=='GKO':
            bounded[key]=items
            continue
        bounded[key]=out=[]
        for item in items:
            path,width,fill,clear=item
            r=width/2
            if box.contains(path.boundingRect().adjusted(-r,-r,r,r)):
                out.append(item)
                continue
            for shape,_ in cam.shapes([item]):
                part=clip.intersected(shape)
                if not part.isEmpty():out.append((part,0,True,clear))
    return bounded


def build_panel(source,layers,v,refs=()):
    box=cam.outline(layers).boundingRect()
    w,h,total_w,total_h=dimensions(box,v)
    nx,ny,g=v['cols'],v['rows'],v['gap']
    count=nx*ny
    width,height=v['width'],v['height']
    left,bottom=(width-total_w)/2,(height-total_h)/2
    if not 1<=count<=100 or min(nx,ny)<1 or g<.1 or v['margin']<0:
        raise ValueError('Выберите до 100 плат и зазор от 0,1 мм')
    if min(left,bottom)+1e-6<v['margin']:
        raise ValueError('С полями требуется минимум %.2f × %.2f мм. Увеличьте заготовку или измените сетку.'%
                         (total_w+2*v['margin'],total_h+2*v['margin']))
    if sum(map(len,layers.values()))*count>650000 or len(source.holes)*count>30000:
        raise ValueError('Слишком много объектов. Уменьшите число копий.')
    check_numbers(source,count)
    if any(not box.adjusted(-.0001,-.0001,.0001,.0001).contains(QPointF(*pt))
           for h in source.holes if h.enabled for pt in (h.start,h.end) if pt):
        raise ValueError('Есть включённые сверления вне габаритов платы. Проверьте отверстия.')
    layers=crop_layers(layers,box)
    p=copy(source)
    p.name=f'{source.name}-panel-{nx}x{ny}'+('-rot90' if v['turn'] else '')
    p.bounds=(left,bottom,width-left,height-bottom)
    p.stock=(width,height)
    p.job=dict(source.job,refs=list(refs),marks=[])
    p.holes=[]
    p.tiles=[]
    p.transforms=[]
    p.panel_gap=g if count>1 else math.inf
    p.soldered=frozenset()
    result={k:[] for k in layers}
    first=source.run or source.next_number
    for n in range(count):
        cx=left+w/2+(n%nx)*(w+g)
        cy=bottom+h/2+(n//nx)*(h+g)
        tr=QTransform().translate(cx,cy).rotate(90*v['turn']).translate(-box.center().x(),-box.center().y())
        p.transforms.append(tr)
        def point(pt):
            q=tr.map(QPointF(*pt))
            return round(q.x(),7),round(q.y(),7)
        tile={'GKO':[]}
        p.tiles.append(tile)
        for k,items in layers.items():
            for path,stroke,fill,clear in items:
                item=(tr.map(path),stroke,fill,clear)
                if k=='GKO':tile[k].append(item)
                result[k].append(item)
        for hole in source.holes:
            p.holes.append(replace(hole,start=point(hole.start),end=point(hole.end) if hole.end else None))
        job=dict(source.job,serial=first+n)
        for mark in source.job['marks']:
            path=tr.map(cam.mark_path(job,mark))
            if not QRectF(cx-w/2,cy-h/2,w,h).contains(path.boundingRect()):
                raise ValueError('Надпись выходит за габариты платы. Проверьте текст в проекте.')
            result.setdefault('G'+mark[0]+'O',[]).append((path,0,True,False))
    p.initial=p.holes.copy()
    p.validate()
    return p,result


class Panel(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.source=src=parent.project
        self.prefs=parent.prefs
        self.board=SimpleNamespace(selected=set(),layers={})
        self.setWindowTitle('PCB Workshop   /   Панелизация')
        self.resize(1060,670)
        self.saved=src.job.get('panel',{})
        if not isinstance(self.saved,dict) or not all(type(self.saved.get(k)) in (int,float)
                for k in ('width','height','gap','margin')) or not all(type(self.saved.get(k)) is int
                for k in ('turn','rows','cols')):self.saved={}
        self.history={}
        self.config=None
        self.project=None
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        layout=QVBoxLayout(self)
        title=QHBoxLayout()
        layout.addLayout(title)
        title.addWidget(label('Панелизация','title'))
        title.addWidget(label(src.name,'chip'))
        title.addStretch()
        self.stats=label('','numbers')
        title.addWidget(self.stats)
        body=QHBoxLayout()
        layout.addLayout(body,1)
        left=QWidget()
        left.setFixedWidth(286)
        body.addWidget(left)
        col=QVBoxLayout(left)
        col.setContentsMargins(0,6,10,0)
        col.addWidget(label('ЗАГОТОВКА   /   ММ','caption'))
        form=QFormLayout()
        col.addLayout(form)
        self.fields={}
        for key,text,default,low,high in [('width','Ширина',src.stock[0],1,3000),('height','Высота',src.stock[1],1,3000),
                ('cols','Столбцы',1,1,100),('rows','Ряды',1,1,100),('gap','Зазор, мм',2,.1,100),('margin','Мин. поле, мм',2,0,500)]:
            f=QSpinBox() if key in ('cols','rows') else QDoubleSpinBox()
            f.setRange(low,high)
            f.setValue(self.saved.get(key,default))
            f.setKeyboardTracking(False)
            f.valueChanged.connect(self.schedule)
            form.addRow(text,f)
            self.fields[key]=f
        turn=QComboBox()
        turn.addItems(['0°','90°'])
        turn.setCurrentIndex(int(bool(self.saved.get('turn',0))))
        turn.currentIndexChanged.connect(self.schedule)
        form.addRow('Поворот',turn)
        self.fields['turn']=turn
        col.addWidget(button('Заполнить заготовку',self.autofit,'light'))
        self.side=QComboBox()
        self.side.addItems(SIDES)
        self.side.currentIndexChanged.connect(self.preview)
        col.addWidget(self.side)
        self.detail=label('','description')
        self.detail.setWordWrap(True)
        col.addWidget(self.detail)
        col.addStretch()
        note=label('Копии идут слева направо, снизу вверх при виде сверху. Реперы панели задаются отдельно в CAM.','muted')
        note.setWordWrap(True)
        col.addWidget(note)
        self.canvas=Canvas(self)
        body.addWidget(self.canvas,1)
        self.info=label('','description')
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        actions=QHBoxLayout()
        layout.addLayout(actions)
        actions.addWidget(button('Закрыть',self.reject))
        actions.addWidget(button('Вписать',self.canvas.reset,'flat'))
        actions.addStretch()
        self.actions=[]
        for text,fn,style in [('Запомнить панель',self.remember,'light'),('DXF…',self.dxf,'light'),('Сверловка…',self.drill,'light'),
                              ('Печать и CAM…',self.cam_dialog,'primary')]:
            b=button(text,fn,style)
            b.setAutoDefault(False)
            self.actions.append(b)
            actions.addWidget(b)
        if self.saved:self.refresh()
        else:self.autofit()

    def values(self):
        return {k:f.currentIndex() if isinstance(f,QComboBox) else f.value() for k,f in self.fields.items()}

    def schedule(self):
        for b in self.actions:b.setEnabled(False)
        self.timer.start(180)

    def autofit(self):
        try:box=cam.outline(self.parent().board.layers).boundingRect()
        except ValueError:return self.refresh()
        count,turn,x,y=fit(box,self.values())
        if count:
            self.fields['turn'].setCurrentIndex(turn)
            self.fields['cols'].setValue(x)
            self.fields['rows'].setValue(y)
        self.refresh()

    def refresh(self):
        self.timer.stop()
        v=self.values()
        self.canvas.reset()
        self.canvas.paint=None
        self.detail.clear()
        self.stats.clear()
        for b in self.actions:b.setEnabled(False)
        try:
            prev=self.state() if self.project else self.saved
            self.history[tuple(prev.get(k) for k in v)]=prev.get('refs',[])
            refs=self.history.get(tuple(v.values()),[])
            p,layers=build_panel(self.source,self.parent().board.layers,v,refs)
            for key in ('drill','clearance','cam','mask','silk'):
                if key in prev:p.job[key]=prev[key]
            p.validate()
            self.project=p
            self.config=v
            self.board.layers=layers
        except (ValueError,OSError,sqlite3.Error) as exc:
            self.info.setText(str(exc))
            return
        self.preview()
        for b in self.actions:b.setEnabled(True)

    def preview(self):
        if not self.project or self.values()!=self.config:return
        p=self.project
        side='TB'[self.side.currentIndex()]
        c=self.canvas
        c.bounds=cam.stock(p)
        c.mx,c.my=(-1 if side=='B' else 1),-1
        layers=self.board.layers
        edge=cam.outline(layers)
        def paint(q):
            q.fillRect(c.bounds,QColor('#273740'))
            q.setPen(QPen(QColor('#789398'),0))
            q.drawRect(c.bounds)
            q.save()
            mask=QColor(p.job['mask'])
            q.fillPath(edge,mask)
            q.setClipPath(edge)
            cam.draw(q,layers.get('G'+side+'L',[]),mask.lighter(138),mask)
            cam.draw(q,layers.get('G'+side+'S',[]),'#e1ba7b',mask)
            cam.draw(q,layers.get('G'+side+'O',[]),p.job['silk'],mask)
            for h in p.holes:
                area=cam.stroke(cam.segment(h.start,h.end),h.diameter) if h.end else cam.circle(h.start,h.diameter)
                q.fillPath(area,QColor('#0f161e'))
            q.restore()
            for x,y,_ in p.job['refs']:q.fillPath(cam.circle((x,y),p.job['drill']),QColor('#ffc35b'))
            q.setPen(QPen(QColor('#ffb961'),0))
            x,y=p.zero
            q.drawLine(QPointF(x-1,y),QPointF(x+1,y))
            q.drawLine(QPointF(x,y-1),QPointF(x,y+1))
        c.paint=paint
        c.reset()
        n=len(p.tiles)
        self.stats.setText(f'{n} шт.    /    {p.stock[0]:g} × {p.stock[1]:g} мм')
        x,y,r,t=p.bounds
        self.detail.setText(f'Поле плат    {r-x:g} × {t-y:g} мм\nПоля X / Y    {x:g} / {y:g} мм\nРеперы    {len(p.job["refs"])}')
        msg='Ноль XY — центр выбранного отверстия первой копии' if p.origin is not None else 'Ноль XY — левый нижний угол заготовки на виде сверху'
        if any('{id' in m[3] for m in self.source.job['marks']):
            first=p.run or p.next_number
            msg+=f'   •   {"Партия" if p.run else "Предпросмотр без резервирования номеров"}   {first:04}–{first+n-1:04}'
        self.info.setText(msg)

    def state(self):
        return dict(self.config,**{k:self.project.job[k] for k in ('refs','drill','clearance','cam','mask','silk') if k in self.project.job})

    def remember(self):
        if self.source.job.get('panel')!=self.state():
            self.parent().change(job=dict(self.source.job,panel=self.state()))
        self.info.setText('Панель записана в настройки проекта. Сохраните проект через Ctrl+S.')

    def change(self,job):
        self.project.job=job

    def dxf(self):
        DxfDialog(self).exec_()

    def drill(self):
        Export(self).exec_()

    def cam_dialog(self):
        Fabrication(self).exec_()
        self.preview()
