"""Start page and persistent workshop preferences."""
import json
from pathlib import Path
from datetime import datetime
from PyQt5.QtCore import Qt, QPointF, QRectF, QSettings
from PyQt5.QtGui import QPainter,QPainterPath,QPen,QColor,QLinearGradient
from PyQt5.QtWidgets import (QFrame,QWidget,QVBoxLayout,QHBoxLayout,QDialog,QLineEdit,QDoubleSpinBox,
    QHeaderView,QTableWidget,QTableWidgetItem,QAbstractItemView,QScrollArea)
from dialogs import label,button,warn


class Preferences:
    def __init__(self):
        self.db=QSettings('PCBWorkshop','Workshop')
        self.recent=json.loads(self.db.value('history','[]'))
        self.tools=json.loads(self.db.value('drills','[]'))
        self.stock=tuple(json.loads(self.db.value('blank','[100,50]')))

    def store(self):
        for key,data in [('history',self.recent),('drills',self.tools),('blank',self.stock)]:
            self.db.setValue(key,json.dumps(data,ensure_ascii=False))
        self.db.sync()

    def remember(self,path,p):
        path=str(Path(path).resolve())
        l,b,r,t=p.bounds
        item=dict(path=path,name=p.name+(f"   /   R{p.revision:02}" if p.token else "")+(f"  №{p.run:04}" if p.run else ""),
                  revision=p.revision if p.token else None,run=p.run,size=f'{r-l:g} × {t-b:g} мм',count=len(p.holes),
                  done=sum(p.done),date=datetime.now().strftime('%d.%m.%Y   %H:%M'))
        self.recent=[item]+[a for a in self.recent if a['path']!=path][:11]
        self.store()


class Banner(QFrame):
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r=QRectF(self.rect())
        clip=QPainterPath()
        clip.addRoundedRect(r,16,16)
        p.setClipPath(clip)
        fill=QLinearGradient(0,0,r.width(),r.height())
        fill.setColorAt(0,QColor('#223446'))
        fill.setColorAt(1,QColor('#143738'))
        p.fillRect(r,fill)
        if r.width()<625:return
        p.translate(r.width()-min(220,(r.width()-390)/2),r.height()/2)
        factor=min(1,(r.width()-390)/405)
        p.scale(factor,factor)
        p.setPen(QPen(QColor('#315053'),1))
        for x in range(-208,226,16):
            for y in range(-128,145,16): p.drawPoint(x,y)
        p.scale(.96,.63)
        p.rotate(-31)
        def rect(x,y,w,h,pen,brush,rad=12):
            p.setPen(QPen(QColor(pen),2))
            p.setBrush(QColor(brush))
            p.drawRoundedRect(QRectF(x,y,w,h),rad,rad)
        for i in [3,2,1,0]:
            rect(-140-i*7,-94+i*13,280,168,'#4c9e8d' if i else '#7de5c3','#173944' if i else '#14594e')
        for side in [0,180]:
            p.save()
            p.rotate(side)
            for i in range(7):
                x=-107+i*12
                path=QPainterPath(QPointF(x,-62))
                path.lineTo(x,-36+i*9)
                path.lineTo(x+24,-12+i*9)
                path.lineTo(-8+i*12,-12+i*9)
                p.setPen(QPen(QColor('#66c7a2'),3))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                p.setBrush(QColor('#ffd68b'))
                p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(x,-64),4.3,4.3)
            for i in range(9):
                rect(-31+i*8,-41,4,82,'#e1ba7d','#e1ba7d',1)
                rect(-41,-31+i*8,82,4,'#e1ba7d','#e1ba7d',1)
            p.restore()
        rect(-33,-33,66,66,'#709893','#122631',5)
        p.setBrush(QColor('#a4d5ba'))
        p.drawEllipse(QPointF(-22,-22),3,3)
        for x in (-125,125):
            for y in (-79,59):
                p.setPen(QPen(QColor('#f2ca89'),4))
                p.setBrush(QColor('#112f37'))
                p.drawEllipse(QPointF(x,y),6,6)


class Home(QWidget):
    def __init__(self,window,icon):
        super().__init__()
        self.win=window
        self.setObjectName('home')
        outer=QHBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        outer.setSpacing(0)
        sidebar=QFrame()
        sidebar.setFixedWidth(260)
        sidebar.setObjectName('side')
        left=QVBoxLayout(sidebar)
        left.setContentsMargins(18,30,18,24)
        left.setSpacing(12)
        brand=QHBoxLayout()
        mark=label('')
        mark.setPixmap(icon)
        brand.addWidget(mark)
        brand.addWidget(label('PCB Workshop','brand'))
        left.addLayout(brand)
        left.addSpacing(32)
        left.addWidget(label('МАСТЕРСКАЯ','caption'))
        left.addWidget(button('＋  Создать проект из ZIP',window.new_project,'primary'))
        from toolbar import icon
        from machine_link import launch
        for title,img,fn in [('Калибровка','crosshair',window.open_calibration),('Станок GRBL','sliders',lambda:launch(window)),('Папка обмена EasyEDA…','arrow-left-right',lambda:window.incoming.choose()),
                             ('Открыть файл     Ctrl+O','folder2-open',window.open_dialog),
                             ('Менеджер свёрл','tools',window.tools_dialog),
                             ('Размер заготовки','box-seam',window.stock_dialog),
                             ('Настройки','gear',window.settings)]:
            control=button(title,fn,'kind')
            control.setIcon(icon(img))
            left.addWidget(control)
        left.addStretch()
        left.addWidget(label('ТЕКСТОЛИТ','caption'))
        self.stock=label('','title')
        left.addWidget(self.stock)
        left.addWidget(label('Толщина  1,6 мм','muted'))
        outer.addWidget(sidebar)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        body=QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll,1)
        v=QVBoxLayout(body)
        v.setContentsMargins(42,38,42,30)
        v.setSpacing(20)
        banner=Banner()
        banner.setMinimumHeight(210)
        banner.setMaximumHeight(240)
        col=QVBoxLayout(banner)
        col.setContentsMargins(29,20,20,20)
        col.addWidget(label('ПЕЧАТНЫЕ ПЛАТЫ     /     PCB WORKSHOP','eyebrow'))
        self.heading=label('','hero')
        col.addWidget(self.heading)
        self.detail=label('','description')
        col.addWidget(self.detail)
        bar=QHBoxLayout()
        self.resume=button('Продолжить',self.last,'primary')
        bar.addWidget(self.resume)
        self.open=button('Открыть плату…',window.open_dialog)
        bar.addWidget(self.open)
        bar.addStretch()
        col.addLayout(bar)
        v.addWidget(banner)
        title=QHBoxLayout()
        title.addWidget(label('Недавние проекты','title'))
        title.addStretch()
        self.clear=button('Очистить список',self.clear_recent,'flat')
        title.addWidget(self.clear)
        v.addLayout(title)
        self.list=QVBoxLayout()
        self.list.setSpacing(7)
        v.addLayout(self.list)
        v.addStretch()
        v.addWidget(label('Перетащите файл в окно     ·     PCBWORK     ZIP     DRL     XLN     JSON','muted'))

    def last(self):
        if self.win.prefs.recent:
            last=self.win.prefs.recent[0]
            self.win.load(last['path'],last.get('revision'),last.get('run'))

    def clear_recent(self):
        self.win.prefs.recent=[]
        self.win.prefs.store()
        self.refresh()

    def forget(self,path):
        self.win.prefs.recent=[i for i in self.win.prefs.recent if i['path']!=path]
        self.win.prefs.store()
        self.refresh()

    def refresh(self):
        prefs=self.win.prefs
        self.stock.setText('%g × %g мм'%prefs.stock)
        while self.list.count():
            widget=self.list.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        recent=prefs.recent
        self.resume.setVisible(bool(recent))
        self.clear.setVisible(bool(recent))
        self.open.setObjectName('' if recent else 'primary')
        self.open.style().unpolish(self.open)
        self.open.style().polish(self.open)
        if recent:
            last=recent[0]
            self.heading.setText(self.heading.fontMetrics().elidedText(last['name'],Qt.ElideRight,355))
            self.detail.setText("Последний проект    ·    "+last['size']+"    ·    "+last['date'])
            self.resume.setEnabled(Path(last['path']).is_file())
        else:
            self.heading.setText('Откройте плату')
            self.detail.setText('Загрузите комплект EasyEDA или файл сверловки.')
            empty=label('Здесь появятся последние открытые проекты.','empty')
            empty.setAlignment(Qt.AlignCenter)
            empty.setMinimumHeight(140)
            self.list.addWidget(empty)
        for entry in recent:
            path=entry['path']
            line=QFrame()
            line.setObjectName('recent')
            row=QHBoxLayout(line)
            row.setContentsMargins(13,10,12,10)
            filetype=Path(path).suffix[1:].upper()
            row.addWidget(label(filetype,'chip'))
            launch=button(Path(path).name,lambda _,f=path:self.win.load(f),'kind')
            launch.setToolTip(path)
            launch.setMinimumWidth(80)
            launch.setMaximumWidth(360)
            row.addWidget(launch,1)
            row.addStretch()
            if Path(path).is_file():
                row.addWidget(label(entry['size']+'     ·     '+str(entry['count'])+' отв.     ·     '+entry['date'],'muted'))
            else:
                row.addWidget(label('Файл перемещён','muted'))
                launch.setEnabled(False)
            remove=button('×',lambda _,f=path:self.forget(f),'arrow')
            remove.setToolTip('Убрать из списка')
            row.addWidget(remove)
            self.list.addWidget(line)


class Stock(QDialog):
    def __init__(self,parent,current,name=None):
        super().__init__(parent)
        self.setWindowTitle('Настройки проекта' if name is not None else 'Текстолит')
        v=QVBoxLayout(self)
        v.setSpacing(16)
        if name is not None:
            v.addWidget(label('Название проекта *','title'))
            self.name=QLineEdit(name)
            self.name.setPlaceholderText('Введите название проекта')
            self.name.selectAll()
            v.addWidget(self.name)
        v.addWidget(label('Размер заготовки, мм','title'))
        row=QHBoxLayout()
        self.fields=[]
        for title,n in zip(['Ширина','Высота'],current):
            box=QDoubleSpinBox()
            box.setRange(1,3000)
            box.setValue(n)
            self.fields.append(box)
            row.addWidget(label(title))
            row.addWidget(box)
        v.addLayout(row)
        v.addWidget(label('Толщина 1,6 мм   ·   Плата по центру заготовки','muted'))
        apply=button('Применить' if name is not None else 'Применить и запомнить',self.accept,'primary')
        v.addWidget(apply)
        if name is not None:
            def validate(text):
                value=text.strip()
                apply.setEnabled(bool(value) and value not in ('.','..') and not any(c in value for c in '/\\'))
            self.name.textChanged.connect(validate)
            validate(name)


class Tools(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('Менеджер свёрл')
        self.resize(670,470)
        v=QVBoxLayout(self)
        v.addWidget(label('Мои свёрла','title'))
        v.addWidget(label('Один диаметр на строку. Подача и обороты необязательны.','muted'))
        self.table=QTableWidget(0,4)
        self.table.setHorizontalHeaderLabels(['Название','Ø, мм','Подача, мм/мин','Об/мин'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        v.addWidget(self.table)
        for tool in parent.prefs.tools:
            self.add(tool)
        row=QHBoxLayout()
        row.addWidget(button('+ Сверло',lambda:self.add(['','','',''])))
        if parent.project:
            row.addWidget(button('Из платы',self.from_board))
        row.addWidget(button('Удалить',self.remove))
        row.addStretch()
        row.addWidget(button('Сохранить',self.commit,'primary'))
        v.addLayout(row)

    def add(self,values):
        i=self.table.rowCount()
        self.table.insertRow(i)
        for j,value in enumerate(values):
            self.table.setItem(i,j,QTableWidgetItem(str(value)))
        self.table.setCurrentCell(i,1)

    def remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()},reverse=True):
            self.table.removeRow(r)

    def from_board(self):
        existing=set()
        for i in range(self.table.rowCount()):
            try:existing.add(float(self.table.item(i,1).text().replace(',','.')))
            except ValueError:pass
        for d in sorted({h.diameter for h in self.parent().project.holes}):
            if d not in existing:
                self.add(['',d,'',''])

    def commit(self):
        values={}
        try:
            for i in range(self.table.rowCount()):
                name,d,f,r=[self.table.item(i,j).text().strip() for j in range(4)]
                d=round(float(d.replace(',','.')),5)
                feed=float(f.replace(',','.')) if f else ''
                speed=int(r) if r else ''
                if not .01<=d<=100 or d in values or (f and not .001<=feed<=100000) or (r and not 1<=speed<=1000000):
                    raise ValueError()
                values[d]=[name,d,feed,speed]
        except ValueError:
            warn(self,f'Строка {i+1}. Проверьте числа и повторы диаметров.')
            return
        prefs=self.parent().prefs
        prefs.tools=[values[d] for d in sorted(values)]
        prefs.store()
        self.accept()
