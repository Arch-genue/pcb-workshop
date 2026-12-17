"""Mask exposure coupons in G54 coordinates, independent of the current board."""
from dataclasses import dataclass
import math
from PyQt5.QtCore import Qt,QRectF,pyqtSignal
from PyQt5.QtGui import QPainter,QPainterPath,QColor,QPen
from PyQt5.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QFormLayout,
                             QDoubleSpinBox,QScrollArea,QComboBox,QMessageBox,QTabBar)
import cam
from dialogs import label,button,save_as,warn
from toolbar import icon,notify


def series(lo,hi,n,digits=0):
    if n==1:return [lo]
    if hi<=lo:raise ValueError('Верхняя граница должна быть больше нижней.')
    values=[round(lo+(hi-lo)*i/(n-1),digits) for i in range(n)]
    if len(set(values))!=n:raise ValueError('Увеличьте диапазон или уменьшите число проб.')
    return values


@dataclass(frozen=True)
class Matrix:
    cols:int=5
    rows:int=5
    slow:int=300
    fast:int=900
    low:float=5
    high:float=25
    maximum:int=0
    size:float=6
    gap:float=2
    margin:float=2
    pitch:float=.08
    pattern:int=0

    @property
    def feeds(self):
        return [int(v) for v in series(self.slow,self.fast,self.rows)]

    @property
    def powers(self):
        return series(self.low,self.high,self.cols,1)

    @property
    def dimensions(self):
        return tuple(self.size*n+self.gap*(n-1)+2*self.margin for n in (self.cols,self.rows))

    def cell(self,c,r):
        stride=self.size+self.gap
        return (chr(65+c)+str(1+r),self.margin+c*stride,self.margin+r*stride,
                self.feeds[r],round(self.maximum*self.powers[c]/100))

    def validate(self):
        if not (1<=self.cols<=9 and 1<=self.rows<=9 and 0<self.slow<=100000 and
                0<self.fast<=100000 and .1<=self.low<=100 and .1<=self.high<=100
                and 0<self.maximum<=100000 and self.maximum==int(self.maximum)):
            raise ValueError('Укажите предел S из настройки $30 вашего GRBL.')
        if not (4<=self.size<=15 and .01<=self.pitch<=.5 and 0<=self.margin<=30 and
                .5<=self.gap<=10 and self.pattern in (0,1)):
            raise ValueError('Проверьте размеры образца и шаг строк.')
        series(self.slow,self.fast,self.rows)
        levels={round(self.maximum*p/100) for p in self.powers}
        if 0 in levels or len(levels)!=self.cols:
            raise ValueError('После округления S равны нулю или повторяются. Измените диапазон.')

    def raster(self):
        # Use the same scan converter and alternating direction as the production mask.
        area=QPainterPath()
        area.addRect(QRectF(0,0,self.size,self.size))
        windows=[]
        if self.pattern==0:
            for i,width in enumerate((.3,.5,.8)):
                slot=QPainterPath()
                slot.addRect(QRectF(self.size*(i+1)/4-width/2,self.size*.3,width,self.size*.4))
                windows.append((slot,0,True,False))
        return list(cam.hatch(area,windows,self.pitch,True))

    def checked_sample(self):
        self.validate()
        sample=self.raster()
        if len(sample)*self.cols*self.rows>160000:
            raise ValueError('Слишком много строк. Увеличьте шаг или уменьшите сетку.')
        return sample

    def blocks(self):
        sample=self.checked_sample()
        for r in range(self.rows):
            for c in range(self.cols):
                name,x,y,feed,power=self.cell(c,r)
                yield name,feed,power,[((x+a,y+b),(x+u,y+v)) for (a,b),(u,v) in sample]

    def program(self):
        return cam.laser_blocks(self.blocks(),self.maximum)

    def table(self):
        self.validate()
        rows=['Cell,X_mm,Y_mm,Feed_mm_min,S,Percent_of_max,Max_S,Cell_mm,Pitch_mm,Pattern']
        for r in range(self.rows):
            for c in range(self.cols):
                name,x,y,f,s=self.cell(c,r)
                rows.append(f'{name},{x:g},{y:g},{f},{s},{self.powers[c]},{self.maximum},{self.size:g},{self.pitch:g},'+
                            ('windows' if not self.pattern else 'solid'))
        return ('\n'.join(rows)+'\n').encode('ascii')


class Grid(QWidget):
    chosen=pyqtSignal(int,int)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420,290)
        self.setCursor(Qt.PointingHandCursor)
        self.selected=None
        self.model=None

    def layout_grid(self):
        m=self.model
        step=min((self.width()-118)/m.cols,(self.height()-100)/m.rows)
        return (self.width()-step*m.cols+62)/2,(self.height()+step*m.rows+8)/2,step

    def mousePressEvent(self,event):
        if not self.model or event.button()!=Qt.LeftButton:return
        x,y,d=self.layout_grid()
        c,r=int((event.x()-x)//d),int((y-event.y())//d)
        if 0<=c<self.model.cols and 0<=r<self.model.rows:self.chosen.emit(c,r)

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#101820'))
        m=self.model
        if not m:
            p.setPen(QColor('#a5bdcd'))
            p.drawText(self.rect(),Qt.AlignCenter,'Проверьте диапазоны подачи и мощности')
            return
        p.setRenderHint(QPainter.Antialiasing)
        x,y,d=self.layout_grid()
        def text(box,value,color='#a5bdcd'):
            p.setPen(QColor(color))
            p.drawText(box,Qt.AlignCenter,value)
        for c,percent in enumerate(m.powers):
            text(QRectF(x+c*d,y-m.rows*d-36,d,32),f'{percent:g}%')
        for r,feed in enumerate(m.feeds):
            text(QRectF(x-86,y-(r+1)*d,80,d),str(feed))
            for c,percent in enumerate(m.powers):
                name,_,_,_,s=m.cell(c,r)
                box=QRectF(x+c*d,y-(r+1)*d,d,d).adjusted(2,2,-2,-2)
                strength=math.sqrt((percent/max(m.powers))*(m.slow/feed))
                p.setBrush(QColor.fromRgbF(.075+.07*strength,.17+.36*strength,.21+.23*strength))
                p.setPen(QPen(QColor('#ffcf7e'),2.5) if self.selected==(c,r) else Qt.NoPen)
                p.drawRoundedRect(box,min(7,d/6),min(7,d/6))
                if d>=60:
                    text(box.translated(0,-d*.29),name,'#f3ffff')
                    if m.maximum:text(box.translated(0,d*.29),f'S{s}','#c6f7ec')
                    if not m.pattern:
                        for i,width in enumerate((.3,.5,.8)):
                            px=x+(c+(i+1)/4)*d
                            width=max(2,d*width/m.size)
                            p.fillRect(QRectF(px-width/2,box.center().y()-d*.11,width,d*.22),QColor('#101820'))
                else:text(box,name,'#f3ffff')
        text(QRectF(x-49,y+4,126,28),'0,0   ↗   G54','#ffcf7e')


WIDTHS=(.10,.15,.20,.25,.30,.40,.50,.60)
HEIGHTS=(.6,.8,1.,1.2,1.5,2.)


def resolution_lines(pitch,margin):
    """Same horizontal scan conversion as the board, including negative apertures."""
    boundary=QPainterPath()
    boundary.addRect(QRectF(0,0,40,30))
    items=[]
    def add(shape,negative=False):
        items.append((shape,0,True,negative))
    def rect(x,y,w,h,negative=False):
        path=QPainterPath()
        path.addRect(QRectF(x-w/2,y-h/2,w,h))
        add(path,negative)
    def text(x,y,value,h):
        add(cam.mark_path({},('T',x,y,value,h)))
    for i,w in enumerate(WIDTHS):
        x=2.5+i*5
        text(x,28.6,f'{w:.2f}',1.1)
        for k in (-2,0,2):
            rect(x+k*w,25,w,4)
            rect(x,20.8+k*w,3.8,w)
        rect(x,16,4.2,5)
        for k in (-2,0,2):rect(x+k*w,16,w,4,True)
        add(cam.circle((x,12),w+.6))
        add(cam.circle((x,12),w),True)
    for i,h in enumerate(HEIGHTS):
        text(3.5+i*6.5,9,'A8',h)
    text(8,4,'PCB',3)
    rect(18,4,5,5)
    add(cam.circle((18,4),2),True)
    for x,n in [(25,3),(31,6),(37,8)]:
        path=QPainterPath()
        for i in range(n):
            angle=math.tau*i/n
            point=x+2.5*math.sin(angle),4+2.5*math.cos(angle)
            if i:path.lineTo(*point)
            else:path.moveTo(*point)
        path.closeSubpath()
        add(path)
    return [((x+margin,y+margin),(u+margin,v+margin))
            for (x,y),(u,v) in cam.hatch(boundary,items,pitch,False)]


class ResolutionView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(420,290)
        self.path=QPainterPath()

    def load(self,m):
        self.lines=resolution_lines(m.pitch,m.margin)
        self.path=QPainterPath()
        for a,b in self.lines:
            self.path.moveTo(*a)
            self.path.lineTo(*b)
        self.width_mm=40+2*m.margin
        self.height_mm=30+2*m.margin
        self.step=30/math.ceil(30/m.pitch)
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#101820'))
        if self.path.isEmpty():return
        scale=min((self.width()-24)/self.width_mm,(self.height()-24)/self.height_mm)
        p.translate(self.width()/2,self.height()/2)
        p.scale(scale,-scale)
        p.translate(-self.width_mm/2,-self.height_mm/2)
        p.fillRect(QRectF(0,0,self.width_mm,self.height_mm),QColor('#203643'))
        p.setPen(QPen(QColor('#80efd0'),self.step,Qt.SolidLine,Qt.FlatCap))
        p.drawPath(self.path)


class Calibration(QWidget):
    def __init__(self,w):
        super().__init__()
        self.workshop=w
        self.db=w.prefs.db
        self.fields={}
        self.model=None
        root=QVBoxLayout(self)
        root.setContentsMargins(0,0,0,0)
        head=QFrame()
        head.setObjectName('header')
        row=QHBoxLayout(head)
        back=button('Назад',w.close_calibration,'light')
        back.setIcon(icon('arrow-left-right'))
        row.addWidget(back)
        row.addWidget(label('Калибровка','title'))
        self.tests=QTabBar()
        self.tests.setDrawBase(False)
        self.tests.addTab('1   Засветка маски')
        self.tests.addTab('2   Разрешение маски')
        row.addWidget(self.tests)
        row.addStretch()
        row.addWidget(label('GRBL 1.1   /   M4   /   $32=1','mono'))
        root.addWidget(head)
        body=QHBoxLayout()
        body.setContentsMargins(14,6,14,12)
        root.addLayout(body,1)
        self.settings=scroll=QScrollArea()
        scroll.setFixedWidth(340)
        scroll.setWidgetResizable(True)
        body.addWidget(scroll)
        panel=QWidget()
        scroll.setWidget(panel)
        form=QFormLayout(panel)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(9)
        defaults=Matrix()
        def field(key,title,lo,hi,step=1,digits=0):
            box=QDoubleSpinBox()
            box.setDecimals(digits)
            box.setRange(lo,hi)
            box.setSingleStep(step)
            box.setKeyboardTracking(False)
            box.setValue(self.db.value('calibration/'+key,getattr(defaults,key),type=float))
            self.fields[key]=box
            form.addRow(title,box)
        form.addRow(label('ЛАЗЕР   /   СТОЛБЦЫ','caption'))
        field('maximum','Предел S · $30',0,100000,100)
        self.fields['maximum'].setSpecialValueText('Укажите $30')
        field('cols','Столбцы',1,9)
        field('low','Мощность от, %',.1,100,1,1)
        field('high','До, %',.1,100,1,1)
        form.addRow(label('ПОДАЧА   /   СТРОКИ','caption'))
        field('rows','Строки',1,9)
        field('slow','Подача от, мм/мин',1,100000,50)
        field('fast','До, мм/мин',1,100000,50)
        form.addRow(label('ОБРАЗЕЦ   /   ММ','caption'))
        self.pattern=QComboBox()
        self.pattern.addItems(['Окна в маске','Сплошная заливка'])
        self.pattern.setCurrentIndex(int(self.db.value('calibration/pattern',0,type=int)==1))
        form.addRow('Рисунок',self.pattern)
        field('size','Сторона пробы',4,15,.5,1)
        field('pitch','Шаг строк',.01,.5,.01,3)
        field('gap','Промежуток',.5,10,.5,1)
        field('margin','Поля образца',0,30,.5,1)
        note=label('Проверьте диапазоны под свой лазер и материал. Значения по умолчанию приведены для примера.','muted')
        note.setWordWrap(True)
        form.addRow(note)
        self.details=QFrame()
        self.details.setObjectName('side')
        self.details.setFixedWidth(310)
        legend=QVBoxLayout(self.details)
        legend.setSpacing(12)
        for title,description in [
            ('Ширина, мм','Слева направо    0,10  ·  0,15  ·  0,20  ·  0,25  ·  0,30  ·  0,40  ·  0,50  ·  0,60'),
            ('Линии и зазоры','В каждой тройке ширина линии равна зазору. Сравните вертикальные и горизонтальные штрихи.'),
            ('Окна и кольца','Проверьте, где открылись все три щели и центр каждого кольца.'),
            ('Надписи A8','Высота слева направо, мм\n0,6  ·  0,8  ·  1,0  ·  1,2  ·  1,5  ·  2,0'),
            ('Полигоны','Оцените сплошность заливки, углы и круглое окно.')]:
            legend.addWidget(label(title,'title'))
            desc=label(description,'description')
            desc.setWordWrap(True)
            legend.addWidget(desc)
        legend.addStretch()
        body.addWidget(self.details)
        right=QVBoxLayout()
        body.addLayout(right,1)
        self.size=label('','title')
        right.addWidget(self.size)
        self.axes=label('','muted')
        right.addWidget(self.axes)
        self.grid=Grid()
        right.addWidget(self.grid,1)
        self.resolution=ResolutionView()
        right.addWidget(self.resolution,1)
        self.info=label('','description')
        self.info.setWordWrap(True)
        right.addWidget(self.info)
        self.status=label('','conflict')
        self.status.setWordWrap(True)
        right.addWidget(self.status)
        select=QHBoxLayout()
        self.choice=label('','chip')
        self.choice.setWordWrap(True)
        select.addWidget(self.choice,1)
        self.apply=button('В CAM маски',self.apply_choice,'light')
        select.addWidget(self.apply)
        right.addLayout(select)
        row=QHBoxLayout()
        right.addLayout(row)
        self.csv=button('Таблица CSV…',lambda:self.export('csv'))
        self.save=button('Сохранить УП…',lambda:self.export('nc'),'primary')
        self.station=button('Открыть в «Станке»',lambda:self.export('machine'),'light')
        for b in (self.csv,self.station,self.save):row.addWidget(b)
        for field in self.fields.values():field.valueChanged.connect(self.refresh)
        self.pattern.currentIndexChanged.connect(self.refresh)
        self.tests.currentChanged.connect(self.refresh)
        self.grid.chosen.connect(self.choose)
        self.refresh()
        c=self.db.value('calibration/chosenCol',-1,type=int)
        r=self.db.value('calibration/chosenRow',-1,type=int)
        if self.valid and 0<=c<self.model.cols and 0<=r<self.model.rows:self.choose(c,r)

    def refresh(self):
        values={k:(b.value() if b.decimals() else int(b.value())) for k,b in self.fields.items()}
        m=Matrix(**values,pattern=self.pattern.currentIndex())
        self.fields['high'].setEnabled(m.cols>1)
        self.fields['fast'].setEnabled(m.rows>1)
        if self.model!=m:self.grid.selected=None
        self.model=m
        self.axes.setText('↑  Подача, мм/мин      →  Мощность, % от $30      •      Цвет условный')
        self.size.setText('Образец   %g × %g мм     ·     %d проб'%(*m.dimensions,m.cols*m.rows))
        self.info.setText(('Три окна 0,3 / 0,5 / 0,8 мм в каждой пробе.' if not m.pattern else 'Сплошные квадраты.')+
            '   A1 внизу слева. Ноль G54 — левый нижний угол образца. Надписи на материал не наносятся.')
        self.grid.model=None
        error=''
        try:
            if m.feeds and m.powers:self.grid.model=m
            self.sample=m.checked_sample()
        except ValueError as exc:error=str(exc)
        self.status.setText(error or 'Проверьте режим лазера и ноль G54. УП не изменяет настройки GRBL и не перемещает Z.')
        self.valid=not error
        for b in (self.csv,self.station,self.save):b.setEnabled(self.valid)
        self.update_choice()
        second=self.tests.currentIndex()==1
        self.grid.setVisible(not second)
        self.settings.setVisible(not second)
        self.csv.setVisible(not second)
        self.resolution.setVisible(second)
        self.details.setVisible(second)
        if second:
            self.resolution.load(m)
            self.size.setText('Разрешение маски   ·   %g × %g мм'%(40+2*m.margin,30+2*m.margin))
            self.axes.setText('Растр УП   ·   Бирюзовый — ход лазера   ·   Размеры в мм')
            self.info.setText('Ноль G54 — левый нижний угол нового образца. Все элементы засвечиваются в одном режиме.')
        self.grid.update()

    def choose(self,c,r):
        self.grid.selected=(c,r)
        if self.valid:self.remember()
        self.update_choice()
        self.grid.update()

    def update_choice(self):
        selected=self.grid.selected
        self.tests.setTabEnabled(1,self.valid and selected is not None)
        self.apply.setEnabled(self.valid and selected is not None and self.workshop.project is not None)
        if selected is None or not self.valid:
            self.choice.setText('Выберите лучшую пробу после проявки, чтобы открыть тест 2.')
            return
        name,x,y,feed,power=self.model.cell(*selected)
        if self.tests.currentIndex()==1:
            self.choice.setText(f'Проба {name}   ·   F{feed}   ·   S{power}   ·   шаг {self.model.pitch:g} мм')
            return
        seconds=60*sum(abs(a[0]-b[0]) for a,b in self.sample)/feed
        area_time=60*math.ceil(self.model.size/self.model.pitch)/(feed*self.model.size)
        self.choice.setText(f'{name}   ·   F{feed}   ·   S{power}   ·   ≈ {area_time:.3f} с/мм²   ·   ход засветки ≈ {seconds:.2f} с'+
                            ('' if self.workshop.project else '   ·   Для CAM откройте проект'))

    def remember(self):
        for key,value in vars(self.model).items():self.db.setValue('calibration/'+key,value)
        c,r=self.grid.selected or (-1,-1)
        self.db.setValue('calibration/chosenCol',c)
        self.db.setValue('calibration/chosenRow',r)

    def apply_choice(self):
        w=self.workshop
        if not (w.project and self.valid and self.grid.selected is not None):return
        name,x,y,feed,power=self.model.cell(*self.grid.selected)
        profiles=dict(w.project.job.get('cam',{}))
        profiles['1']=dict(profiles.get('1',{}),feed=feed,power=power,max=self.model.maximum,pitch=self.model.pitch)
        profiles['1'].setdefault('inverse',1)
        self.remember()
        w.change(job=dict(w.project.job,cam=profiles))
        w.close_calibration()
        notify(w,f'Проба {name}   ·   F{feed} S{power}   ·   Параметры маски применены')

    @property
    def p(self):
        return self.workshop.project

    def program(self):
        if self.tests.currentIndex()==0:return self.model.program()
        name,_,_,feed,power=self.model.cell(*self.grid.selected)
        return cam.laser_blocks([('RESOLUTION '+name,feed,power,self.resolution.lines)],self.model.maximum)

    def export(self,kind):
        if not self.valid:return
        m=self.model
        name=f'mask-test-{m.cols}x{m.rows}'
        try:
            if kind=='csv':
                if save_as(self,name+'.csv',m.table()):self.remember()
                return
            if self.tests.currentIndex()==1:
                cell,_,_,feed,power=m.cell(*self.grid.selected)
                name=f'mask-resolution-{cell}-F{feed}-S{power}'
            data=self.program()
            if kind=='machine':
                from machine_link import launch
                launch(self,data,name+'.nc',True)
            else:
                if QMessageBox.question(self,'Проверка GRBL',
                    f'Лазер M4, $32=1, $30={m.maximum}. Проверьте рабочий ноль G54 и диапазоны F и S. Сохранить УП?',
                    QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return
                if not save_as(self,name+'.nc',data):return
            self.remember()
        except (ValueError,OSError) as exc:warn(self,exc)
