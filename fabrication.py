"""Shared production preview and true-size vector print layout."""
import math
from PyQt5.QtCore import Qt,QPointF,QRectF,QBuffer,QIODevice,QMarginsF,QTimer
from PyQt5.QtGui import (QPainter,QPen,QColor,QTransform,QPdfWriter,QPageSize,QPageLayout,
                         QPainterPath,QPixmap)
from PyQt5.QtWidgets import (QWidget,QDialog,QHBoxLayout,QVBoxLayout,QFormLayout,QComboBox,
    QDoubleSpinBox,QLineEdit,QCheckBox,QStackedWidget,QColorDialog,QMessageBox,QScrollArea,
    QPlainTextEdit,QTabBar)
from dialogs import label,button,warn,save_as
import cam

SIDES=['Верх • TOP','Низ • BOTTOM']
MODES=['Фотошаблоны и печать','Лазер • маска','Реперные отверстия','Фрезеровка','Шелкография и цвет','Лазер • шелкография']


def sheet_grid(stock,sides,paper,vertical,gap,dx,dy,fill,margin):
    w,h=stock
    width=w+(w+gap)*(len(sides)>1 and not vertical)
    height=h+(h+gap)*(len(sides)>1 and vertical)
    border=margin if fill else .1
    def count(size,span,offset):
        space=size-2*(border+abs(offset))
        n=max(0,math.floor((space+gap+1e-8)/(span+gap)))
        return n if fill else min(1,n)
    cols=count(paper[0],width,dx)
    rows=count(paper[1],height,dy)
    return cols,rows,width,height


def sheet(p,layers,kind,sides,paper,vertical,gap,dx,dy,mirror,trim,grid):
    cam.require_stock(p)
    w,h=p.stock
    cols,rows,width,height=grid
    if not cols*rows:
        raise ValueError(f'На листе не помещается поле {width:g} × {height:g} мм. Проверьте поля и смещение.')
    if cols*rows>1000:
        raise ValueError('Более 1000 комплектов на листе. Увеличьте промежуток.')
    x=(paper[0]-cols*width-(cols-1)*gap)/2+dx
    y=(paper[1]-rows*height-(rows-1)*gap)/2+dy
    plans=[]
    center=cam.stock(p).center()
    for i,side in enumerate(sides):
        items=cam.artwork(p,layers,side,kind)
        if not items:raise ValueError('Пустой слой '+side)
        for r in range(rows):
            for col in range(cols):
                left=x+col*(width+gap)+(0 if vertical else i*(w+gap))
                top=y+r*(height+gap)+(i*(h+gap) if vertical else 0)
                tr=QTransform().translate(left+w/2,top+h/2)
                tr.scale(-1 if side in mirror else 1,-1).translate(-center.x(),-center.y())
                plans.append((tr,items))
    edge=cam.outline(layers)
    def paint(q):
        q.fillRect(QRectF(0,0,*paper),Qt.white)
        for tr,items in plans:
            q.save()
            q.setTransform(tr,True)
            q.save()
            q.setClipPath(edge)
            cam.draw(q,items,Qt.black)
            if kind=='L':
                for hole in p.holes:
                    if hole.end:continue
                    if hole.kind=='npth':q.fillPath(cam.circle(hole.start,hole.diameter+.4),Qt.black)
                    q.fillPath(cam.circle(hole.start,min(.3,hole.diameter)),Qt.white)
            q.restore()
            q.setBrush(Qt.NoBrush)
            q.setPen(QPen(Qt.black,.10))
            if trim:
                q.drawRect(cam.stock(p))
                if kind=='L':q.drawPath(edge)
            for x0,y0,i in p.job['refs']:
                if i is not None and kind!='L':continue
                q.drawEllipse(QPointF(x0,y0),p.job['drill']/2,p.job['drill']/2)
                q.fillPath(cam.circle((x0,y0),.24),Qt.white)
            q.restore()
    return paint


def pdf(paper,paint):
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    writer=QPdfWriter(buf)
    writer.setResolution(2540)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4 if min(paper)==210 else QPageSize.A3),
        QPageLayout.Landscape if paper[0]>paper[1] else QPageLayout.Portrait,QMarginsF(),QPageLayout.Millimeter))
    q=QPainter(writer)
    q.scale(100,100)
    paint(q)
    q.end()
    del writer
    return bytes(buf.data())


class Canvas(QWidget):
    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.setMinimumSize(380,280)
        self.setMouseTracking(True)
        self.start=None
        self.paint=None
        self.reset()

    def reset(self):
        self.zoom=1
        self.pan=QPointF()
        self.image=None
        self.update()

    def matrix(self):
        rect=self.bounds
        scale=min((self.width()-28)/rect.width(),(self.height()-28)/rect.height())*self.zoom
        pos=QPointF(self.rect().center())+self.pan
        return QTransform().translate(pos.x(),pos.y()).scale(scale*self.mx,scale*self.my).translate(
            -rect.center().x(),-rect.center().y())

    def paintEvent(self,e):
        q=QPainter(self)
        q.fillRect(self.rect(),QColor('#0f161e'))
        if not self.paint:return
        if self.image is None or self.image.size()!=self.size():
            self.image=QPixmap(self.size())
            self.image.fill(QColor('#0f161e'))
            brush=QPainter(self.image)
            brush.setRenderHint(QPainter.Antialiasing)
            brush.setTransform(self.matrix())
            self.paint(brush)
            brush.end()
        q.drawPixmap(0,0,self.image)

    def wheelEvent(self,e):
        if not self.paint:return
        pt=self.matrix().inverted()[0].map(QPointF(e.pos()))
        self.zoom=min(100,max(.6,self.zoom*1.25**(e.angleDelta().y()/120)))
        self.pan+=QPointF(e.pos())-self.matrix().map(pt)
        self.image=None
        self.update()

    def mousePressEvent(self,e):
        self.start=self.last=e.pos()

    def mouseMoveEvent(self,e):
        if not self.paint:return
        if self.start is not None:
            self.pan+=QPointF(e.pos()-self.last)
            self.last=e.pos()
            self.image=None
            self.update()
        if hasattr(self.owner,'mode') and self.owner.mode.currentIndex():
            pt=self.matrix().inverted()[0].map(QPointF(e.pos()))
            x,y=self.owner.p.local((pt.x(),pt.y()))
            self.owner.xy.setText(f'X {self.mx*x:.3f}   Y {y:.3f} мм')

    def mouseReleaseEvent(self,e):
        if hasattr(self.owner,'place') and self.paint and self.start is not None and (e.pos()-self.start).manhattanLength()<4 and e.button()==Qt.LeftButton:
            self.owner.place(self.matrix().inverted()[0].map(QPointF(e.pos())))
        self.start=None


class Fabrication(QDialog):
    def __init__(self,parent,index=0):
        super().__init__(parent)
        self.p=parent.project
        self.layers=parent.board.layers
        self.setWindowTitle('PCB Workshop   /   Производство')
        self.resize(1100,min(740,self.screen().availableGeometry().height()-65))
        v=QVBoxLayout(self)
        head=QHBoxLayout()
        v.addLayout(head)
        head.addWidget(label(self.p.name,'title'))
        head.addStretch()
        head.addWidget(label('CNC3018   /   GRBL 1.1','chip'))
        self.mode=QTabBar()
        self.mode.setDrawBase(False)
        for name in MODES:self.mode.addTab(name)
        v.addWidget(self.mode)
        body=QHBoxLayout()
        v.addLayout(body,1)
        scroll=QScrollArea()
        scroll.setFixedWidth(348)
        scroll.setWidgetResizable(True)
        body.addWidget(scroll)
        self.stack=QStackedWidget()
        scroll.setWidget(self.stack)
        right=QVBoxLayout()
        body.addLayout(right,1)
        self.canvas=Canvas(self)
        right.addWidget(self.canvas,1)
        line=QHBoxLayout()
        right.addLayout(line)
        self.xy=label('','mono')
        line.addWidget(self.xy)
        line.addStretch()
        line.addWidget(button('Вписать',self.canvas.reset,'flat'))
        self.info=label('','description')
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(44)
        right.addWidget(self.info)
        bottom=QHBoxLayout()
        v.addLayout(bottom)
        bottom.addWidget(button('Закрыть',self.accept))
        bottom.addStretch()
        bottom.addWidget(button('Запомнить настройки',self.remember,'light'))
        self.code=button('Проверить код…',self.show_code)
        bottom.addWidget(self.code)
        self.machine=button('Открыть в «Станке»',self.open_station)
        bottom.addWidget(self.machine)
        self.savebtn=button('Сохранить…',self.save,'primary')
        bottom.addWidget(self.savebtn)
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.blockkey=None
        self.scan_key=None
        self.fields={}
        for i in range(len(MODES)):
            page=QWidget()
            self.stack.addWidget(page)
            form=QFormLayout(page)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            self.form=form
            self.fields[i]={}
            self.current=i
            self.build(i)
        for i,fields in self.fields.items():
            saved=self.p.job.get('cam',{}).get(str(i),{})
            for k,w in fields.items():
                if k not in saved:continue
                val=saved[k]
                if isinstance(w,QComboBox) and type(val)==int and 0<=val<w.count():w.setCurrentIndex(val)
                elif isinstance(w,QCheckBox) and type(val)==bool:w.setChecked(val)
                elif isinstance(w,QDoubleSpinBox) and type(val) in (float,int):w.setValue(val)
        self.mode.setCurrentIndex(index)
        self.mode.currentChanged.connect(self.switch)
        self.switch(index)

    def field(self,key,name,values,lo=0,hi=100000):
        if isinstance(values,list):
            w=QComboBox()
            w.addItems(values)
            signal=w.currentIndexChanged
        elif isinstance(values,str):
            w=QLineEdit(values)
            w.setMaxLength(80)
            signal=w.textChanged
        elif isinstance(values,bool):
            w=QCheckBox(name)
            w.setChecked(values)
            signal=w.toggled
        else:
            w=QDoubleSpinBox()
            w.setDecimals(3 if hi<1000 else 0)
            w.setRange(lo,hi)
            w.setValue(values)
            w.setSingleStep(.05 if hi<1000 else 10)
            w.setKeyboardTracking(False)
            signal=w.valueChanged
        signal.connect(self.schedule)
        self.fields[self.current][key]=w
        if isinstance(values,bool):self.form.addRow(w)
        else:self.form.addRow(name,w)
        return w

    def note(self,text):
        w=label(text,'muted')
        w.setWordWrap(True)
        self.form.addRow(w)
        return w

    def build(self,i):
        f=self.field
        add=self.form.addRow
        j=self.p.job
        if i==0:
            f('kind','Шаблон',['Медь • ЛУТ','Маска • окна','Шелкография'])
            f('side','Стороны',['Обе стороны']+SIDES)
            f('paper','Бумага',['A4','A3'])
            f('fill','Копии',['Один комплект','Заполнить лист • авто','Заполнить лист • вручную'])
            f('margin','Поля листа, мм',5,.1,100)
            f('portrait','Ориентация',['Альбомная','Книжная'])
            f('vertical','Раскладка',['Рядом','Друг под другом'])
            f('mirror','Зеркально',['Только верх','Только низ','Обе стороны','Не отражать'])
            f('gap','Промежуток, мм',0,0,400)
            f('dx','От центра вправо',0,-400,400)
            f('dy','От центра вниз',0,-400,400)
            f('trim','Рамки отреза и контур ЛУТ',True)
            self.note('Смещение в мм. Верх первым. Чёрный на маске обозначает окна. Печатайте PDF в масштабе 100 % без подгонки.')
        elif i in (1,5):
            f('side','Сторона',SIDES)
            if i==5:
                f('inverse','Засветка',['Рисунок шелкографии','Фон вокруг рисунка'])
                f('protect','Исключить окна маски и отверстия',True)
                self.note('Слой GTO или GBO и надписи проекта. Бирюзовым показан ход с включённым лазером. Проверьте полярность материала.')
            else:f('inverse','Обработка',['Выжечь окна','Засветить вокруг окон'])
            f('pitch','Шаг строк, мм',.08,.01,2)
            f('feed','Подача, мм/мин',0)
            f('max','Предел $30',0)
            f('power','Мощность S',0)
            self.note('M4 • $32=1. Без движения Z. Низ отражается по X относительно нуля проекта. Переверните плату вокруг оси Y и заново привяжите ноль. Укажите S и подачу по пробному образцу.')
        elif i in (2,3):
            if i==2:
                f('source','Щелчок',['Выбрать отверстие','Добавить в заготовке','Удалить репер'])
                f('d','Сверло Ø, мм',j['drill'],.1,10)
                f('gap','Запас, мм',j['clearance'],.05,10)
                self.note('Красная зона запрещена для новых центров. Готовое отверстие выбирается по центру. Точки хранятся отдельно от Excellon.')
                add(button('Убрать последний',lambda:self.remove('refs')))
                self.refs=self.note('')
            else:
                f('scope','Задание',['Только пазы','Внешний контур','Пазы → контур'])
                f('d','Фреза Ø, мм',.6,.1,10)
                f('feed','XY, мм/мин',0)
                self.tabs=f('tabs','4 перемычки 2 × 0,4 мм',True)
                self.note('Неглубокие проходы с отводом. Ширина пазов по исходной плате. Перемычки выделены оранжевым. Проверьте их положение и крепление детали.')
            f('safe','Отвод Z, мм',3,.1,50)
            f('depth','Глубина, мм',1.7,.01,5)
            f('step','За проход, мм',.15 if i==3 else .5,.025,.3 if i==3 else 3)
            f('plunge','Z, мм/мин',0)
            f('speed','Шпиндель S',0)
            f('delay','Разгон, с',2,.1,60)
            self.note('M3 • $32=0. Z0 на поверхности. Проверьте подкладку, зажимы и соответствие S настройке $30.')
        else:
            f('side','Сторона',SIDES)
            for key,name in [('mask','Цвет маски'),('silk','Цвет краски')]:
                add(button(name,lambda _,k=key:self.color(k)))
            if not hasattr(self.p,'tiles'):
                add(button('Текст на плате  →',self.open_text,'light'))
            add(button('Лазерная шелкография  →',self.open_silk,'light'))
            add(label('ПРОВЕРКА  /  ММ','caption'))
            f('show','Подсветить замечания',True)
            f('line','Мин. штрих',.15,.01,2)
            f('minh','Мин. высота',1,.1,10)
            f('gap','Зазор',.15,.01,3)
            self.note('Ориентир — JLCPCB. Высота проверяется для своих надписей, толщина — для штрихов Gerber. Красный показывает нарушения.')

    def remember(self):
        self.refresh()
        profiles=dict(self.p.job.get('cam',{}))
        profiles[str(self.mode.currentIndex())]={k:v for k,v in self.val.items() if k not in ('source','side')}
        self.parent().change(job=dict(self.p.job,cam=profiles))
        self.info.setText('Параметры записаны в панель. Нажмите «Запомнить панель» после закрытия CAM.' if hasattr(self.p,'tiles')
                          else 'Параметры вкладки записаны в проект. Сохраните его через Ctrl+S.')

    def schedule(self):
        self.savebtn.setEnabled(False)
        self.code.setEnabled(False)
        self.machine.setEnabled(False)
        self.timer.start(160)

    def switch(self,i):
        self.stack.setCurrentIndex(i)
        self.canvas.reset()
        self.xy.setText('Колесо — масштаб   •   Перетаскивание — сдвиг')
        self.machine.setVisible(i in (1,2,3,5))
        self.code.setVisible(i in (1,2,3,5))
        self.savebtn.setText('К шаблону печати →' if i==4 else 'Сохранить PDF…' if not i else 'Сохранить УП…')
        self.refresh()

    def change(self,**kwargs):
        self.parent().change(job=dict(self.p.job,**kwargs))
        self.refresh()

    def remove(self,key):
        self.change(**{key:self.p.job[key][:-1]})

    def color(self,key):
        value=QColorDialog.getColor(QColor(self.p.job[key]),self)
        if value.isValid():self.change(**{key:value.name()})

    def open_silk(self):
        self.fields[5]['side'].setCurrentIndex(self.fields[4]['side'].currentIndex())
        self.mode.setCurrentIndex(5)

    def open_text(self):
        window=self.parent()
        self.accept()
        window.set_mode('text')
        window.text_side.setCurrentIndex(self.fields[4]['side'].currentIndex())

    def place(self,pt):
        if self.timer.isActive():self.refresh()
        i=self.mode.currentIndex()
        j=self.p.job
        x,y=round(pt.x(),4),round(pt.y(),4)
        try:
            if i==2:
                refs=j['refs'].copy()
                source=self.val['source']
                if source==2:
                    if not refs:return
                    nearest=min(refs,key=lambda r:math.dist(r[:2],(x,y)))
                    if math.dist(nearest[:2],(x,y))>max(j['drill'],1):return
                    refs.remove(nearest)
                else:
                    idx=None
                    if source==0:
                        idx=min(range(len(self.p.holes)),key=lambda k:math.dist(self.p.holes[k].center,(x,y)))
                        h=self.p.holes[idx]
                        if math.dist(h.center,(x,y))>max(h.diameter/2,7/abs(self.canvas.matrix().m11())):
                            raise ValueError('Укажите центр отверстия')
                        x,y=h.center
                    refs.append([x,y,idx])
                    from copy import copy
                    candidate=copy(self.p)
                    candidate.job=dict(j,refs=refs)
                    cam.check_refs(candidate,self.blocked)
                self.change(refs=refs)
        except (ValueError,OSError) as e:self.info.setText(str(e))

    def refresh(self):
        self.timer.stop()
        i=self.mode.currentIndex()
        v=self.val={}
        for k,w in self.fields[i].items():
            v[k]=(w.currentIndex() if isinstance(w,QComboBox) else w.isChecked() if isinstance(w,QCheckBox)
                  else w.text() if isinstance(w,QLineEdit) else w.value())
        self.savebtn.setEnabled(False)
        self.code.setEnabled(False)
        self.canvas.paint=None
        self.canvas.image=None
        self.canvas.update()
        self.machine.setEnabled(False)
        self.data=None
        self.info.clear()
        try:
            self.prepare(i,v)
        except (ValueError,OverflowError) as e:
            self.info.setText(str(e))
            return
        self.savebtn.setEnabled(True)
        self.code.setEnabled(bool(self.data))
        self.machine.setEnabled(bool(self.data))

    def prepare(self,i,v):
        c=self.canvas
        p=self.p
        layers=self.layers
        c.mx,c.my=1,-1
        self.filename=p.output_name+'-'
        if i==0:
            kind='LSO'[v['kind']]
            sides=['TB','T','B'][v['side']]
            self.paper=(420,297) if v['paper'] else (297,210)
            fill=v['fill']
            self.fields[0]['portrait'].setEnabled(fill!=1)
            self.fields[0]['margin'].setEnabled(bool(fill))
            self.fields[0]['vertical'].setEnabled(len(sides)>1)
            if v['portrait']:self.paper=self.paper[::-1]
            def layout(paper):
                return sheet_grid(p.stock,sides,paper,v['vertical'],v['gap'],v['dx'],v['dy'],fill,v['margin'])
            grid=layout(self.paper)
            if fill==1:
                other=layout(self.paper[::-1])
                if other[0]*other[1]>grid[0]*grid[1]:
                    self.paper=self.paper[::-1]
                    grid=other
            cols,rows=grid[:2]
            count=cols*rows
            c.bounds=QRectF(0,0,*self.paper)
            c.my=1
            c.paint=sheet(p,layers,kind,sides,self.paper,v['vertical'],v['gap'],v['dx'],v['dy'],
                          ['T','B','TB',''][v['mirror']],v['trim'],grid)
            self.filename+=['ЛУТ','Маска','Шелкография'][v['kind']]+'-'+sides+(f'-x{count}' if fill else '')+'.pdf'
            self.info.setText(f'PDF   •   {self.paper[0]} × {self.paper[1]} мм   /   1 : 1   /   {cols} × {rows}   /   '
                              f'Комплектов: {count}   •   Шаблонов: {count*len(sides)}')
            return
        c.bounds=cam.stock(p)
        l,b,r,t=p.bounds
        c.bounds=c.bounds.united(QRectF(l,b,r-l,t-b))
        side='TB'[v.get('side',0)]
        c.mx=-1 if side=='B' else 1
        if i==4:
            edge=cam.outline(layers)
            silk=cam.artwork(p,layers,side,'O')
            openings=cam.artwork(p,layers,side,'S')
            errors=cam.silk_check(p,layers,side,v['line'],v['minh'],v['gap'])
            def render(q):
                mask=QColor(p.job['mask'])
                q.fillPath(edge,mask)
                q.setClipPath(edge)
                cam.draw(q,layers.get('G'+side+'L',[]),mask.lighter(124),mask)
                cam.draw(q,openings,'#deb675',mask)
                for hole in p.holes:
                    q.fillPath(cam.stroke(cam.segment(hole.start,hole.end),hole.diameter) if hole.end else
                               cam.circle(hole.start,hole.diameter),QColor('#101820'))
                cam.draw(q,silk,p.job['silk'],mask)
                if v['show']:cam.draw(q,[item for item,_ in errors],'#ff4863')
            c.paint=render
            self.info.setText(f'Объектов {len(silk)}   /   Замечаний {len(errors)}   '+', '.join(sorted({part for _,reason in errors for part in reason.split(', ')})))
            return
        preview=[]
        bridges=[]
        def render(q):
            q.fillRect(cam.stock(p),QColor('#24303a'))
            q.setPen(QPen(QColor('#80cdb5'),0))
            for path,*_ in layers.get('GKO',[]):q.drawPath(path)
            if i==2:
                if self.blocked is not None:
                    for area in self.blocked:q.fillPath(area,QColor('#703744'))
                    margin=v['d']/2+v['gap']
                    q.setPen(QPen(QColor('#993d50'),2*margin))
                    q.drawRect(cam.stock(p))
                for h in p.holes:
                    if not h.end:q.fillPath(cam.circle(h.center,h.diameter),QColor(
                        '#63e5bb' if h.enabled and min(h.original or h.diameter,h.diameter)>=v['d'] else '#101820'))
                for x,y,_ in p.job['refs']:
                    q.fillPath(cam.circle((x,y),v['d']),QColor('#ffd573'))
                    q.setPen(QPen(QColor('#ffd573'),.12))
                    q.setBrush(Qt.NoBrush)
                    q.drawEllipse(QPointF(x,y),v['d']/2+.45,v['d']/2+.45)
            else:
                q.setPen(QPen(QColor('#54dabe'),v.get('pitch',v.get('d')),Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                for path in preview:q.drawPath(path)
                if bridges:
                    q.setPen(QPen(QColor('#ffc46b'),v['d'],Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                    for path in bridges:q.drawPath(path)
            x,y=p.zero
            q.setPen(QPen(QColor('#ffa145'),0))
            q.drawLine(QPointF(x-1,y),QPointF(x+1,y))
            q.drawLine(QPointF(x,y-1),QPointF(x,y+1))
        c.paint=render
        if i in (1,5):
            key=(i,side,v['pitch'],v['inverse'],v.get('protect',False),tuple(map(tuple,p.job['marks'])))
            if key!=self.scan_key:
                self.scan_lines=cam.scan(p,layers,side,'O' if i==5 else 'S',v['pitch'],bool(v['inverse']),v.get('protect',False))
                self.scan_key=key
            lines=self.scan_lines
            for k,(a,b) in enumerate(lines):
                if k%500==0:preview.append(QPainterPath())
                preview[-1].moveTo(*a)
                preview[-1].lineTo(*b)
            self.data=cam.laser(p,lines,side,v['feed'],v['power'],v['max'])
            if i==5:
                self.filename+='laser-silk-'+side+('-background' if v['inverse'] else '-print')
            else:self.filename+='laser-'+side+('-expose' if v['inverse'] else '-open')
            count=len(lines)
        else:
            tabs=0
            if i==2:
                if (v['d'],v['gap'])!=self.blockkey:
                    self.parent().change(job=dict(p.job,drill=v['d'],clearance=v['gap']))
                    try:self.blocked=list(cam.keepouts(p,layers,v['d'],v['gap']))
                    except ValueError:self.blocked=None
                    self.blockkey=(v['d'],v['gap'])
                names=['X %.3f   Y %.3f'%p.local((x,y)) for x,y,_ in p.job['refs']]
                self.refs.setText('\n'.join(names[-4:]))
                self.refs.setToolTip('\n'.join(names))
                if self.blocked is None and v['source']==1:
                    raise ValueError('Свободное размещение недоступно. Проверьте заготовку и оба слоя меди.')
                points=cam.check_refs(p,self.blocked)
                if not points:raise ValueError('Выберите реперы на плате. Зелёным отмечены подходящие отверстия.')
                paths=[[point] for point in points]
                self.filename+='refs'
            else:
                self.tabs.setEnabled(v['scope']!=0)
                if v['scope'] and v['tabs'] and hasattr(p,'tiles') and min(p.bounds[:2])<=v['d']:
                    raise ValueError('Для перемычек оставьте по краям панели поля больше диаметра фрезы.')
                if v['scope'] and v['tabs'] and getattr(p,'panel_gap',math.inf)<=2*v['d']:
                    raise ValueError('Для перемычек нужен зазор больше двух диаметров фрезы. Увеличьте зазор панели.')
                paths=cam.mill_paths(p,layers,v['d'],v['scope']!=1,v['scope']!=0)
                for pts in paths:
                    path=QPainterPath(QPointF(*pts[0]))
                    for pt in pts[1:]:path.lineTo(*pt)
                    preview.append(path)
                if v['scope'] and v['tabs']:
                    tabs=2+v['d']
                    for loop in paths[-len(getattr(p,'tiles',[None])):]:
                        for part in cam.split_tabs(loop,tabs)[1::2]:
                            bridge=QPainterPath(QPointF(*part[0]))
                            for pt in part[1:]:bridge.lineTo(*pt)
                            bridges.append(bridge)
                self.filename+=['slots','outline','slots-outline'][v['scope']]
            local=[[p.local(pt) for pt in path] for path in paths]
            self.data=cam.spindle(local,v['safe'],v['depth'],v['step'],v['plunge'],v.get('feed',v['plunge']),v['speed'],v['delay'],tabs,len(getattr(p,'tiles',[None])))
            count=len(paths)
            self.filename+=f"-D{v['d']:g}"
        self.filename+='.nc'
        points=(point for line in lines for point in line) if i in (1,5) else (point for path in paths for point in path)
        xmin=ymin=math.inf
        xmax=ymax=-math.inf
        for x,y in points:
            xmin,xmax=min(x,xmin),max(x,xmax)
            ymin,ymax=min(y,ymin),max(y,ymax)
        x1,y1=p.local((xmin,ymin))
        x2,y2=p.local((xmax,ymax))
        if side=='B':x1,x2=-x2,-x1
        self.info.setText(f'G54   •   Ноль XY {p.zero[0]:g}, {p.zero[1]:g}   /   Траекторий {count}   /   Строк {self.data.count(bytes([10]))}\n'
                          f'Координаты УП   X {x1:.3f} … {x2:.3f}   /   Y {y1:.3f} … {y2:.3f} мм')

    def show_code(self):
        d=QDialog(self)
        d.setWindowTitle(self.filename)
        box=QVBoxLayout(d)
        text=QPlainTextEdit()
        text.setReadOnly(True)
        text.setObjectName('code')
        text.setPlainText(self.data.decode('ascii'))
        box.addWidget(text)
        d.resize(580,620)
        d.exec_()

    def open_station(self):
        from machine_link import launch
        i=self.mode.currentIndex()
        if self.data and self.confirm_numbers(i):
            launch(self,self.data,self.filename,i in (1,5))

    def confirm_numbers(self,i):
        if hasattr(self.p,'tiles') and not self.p.run and (i==5 or (not i and self.val['kind']==2)):
            if any('{id' in m[3] for m in self.parent().source.job['marks']):
                if QMessageBox.question(self,'Предварительные номера',
                        'Номера панели ещё не зарезервированы. Для выпуска откройте первый экземпляр партии. Использовать предварительный вариант?',
                        QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return False
        return True

    def save(self):
        i=self.mode.currentIndex()
        if i==4:
            side=self.val['side']
            self.fields[0]['kind'].setCurrentIndex(2)
            self.fields[0]['side'].setCurrentIndex(side+1)
            self.mode.setCurrentIndex(0)
            return
        if not self.confirm_numbers(i):return
        if i:
            mode='Лазер M4, $32=1' if i in (1,5) else 'Шпиндель M3, $32=0'
            if QMessageBox.question(self,'Проверка GRBL',mode+'. Настройки контроллера не меняются. Проверьте режим, установку и ноль G54 перед запуском. Сохранить УП?',
                                    QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return
        try:save_as(self,self.filename,self.data if i else pdf(self.paper,self.canvas.paint))
        except OSError as e:warn(self,e)
