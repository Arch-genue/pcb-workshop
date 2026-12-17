"""PCB Workshop • GRBL workstation. Preview and serial control."""
from pathlib import Path

from PyQt5.QtCore import Qt, QPointF, QTimer, QSize
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,
    QComboBox,QButtonGroup,QSlider,QLineEdit,QPlainTextEdit,QFileDialog,QCheckBox,
    QSpinBox,QStackedWidget,QSizePolicy,QMessageBox,QScrollArea)

from dialogs import label,button
from toolbar import icon
from machine_view import Plan,parse,example,MAX_BYTES
from machine_controls import Controls

STYLE="""
QWidget {background:#111a24}
QFrame#card,QFrame#top {background:#1b2632;border:1px solid #2d3b49;border-radius:9px}
QFrame#top {border-radius:0}
QLabel,QCheckBox {background:transparent}
QLabel#heading {font-weight:650;font-size:15px}
QLabel#readout {font-family:"DejaVu Sans Mono";font-size:25px;font-weight:bold}
QLabel#smallnum {font-family:"DejaVu Sans Mono";color:#adc0d3;font-size:13px}
QLabel#warning {background:#3a3126;color:#ffca81;border-radius:5px;font-weight:600;padding:5px 9px}
QLabel#mode {font-weight:bold;font-size:16px}
QPushButton {padding:6px 9px}
QPushButton#move {font-size:16px;font-weight:600;padding:5px;background:#293b4b}
QPushButton#move:hover {background:#355d65}
QPushButton#move:pressed {background:#387d72}
QPushButton#zero {font-size:12px;padding:5px}
QPushButton#choice {background:#202e3b;border:1px solid #344556;color:#afc2d4}
QPushButton#choice:checked {background:#214743;border:1px solid #428d80;color:#7bf0d1}
QPushButton#choice[laser=true]:checked {background:#473725;border-color:#976734;color:#ffcb88}
QPushButton#start {background:#62dfc1;color:#102d29;border:none;font-weight:bold;padding:8px 13px}
QPushButton#stop {background:#472e39;color:#ff9da7;border:1px solid #804452}
QPushButton:disabled {background:#202b36;color:#788b9f;border:1px solid #354454}
QComboBox,QLineEdit,QSpinBox {padding:6px;background:#111b26;border-radius:5px;border:1px solid #344555}
QPlainTextEdit {font-family:"DejaVu Sans Mono";font-size:12px;border:0;background:#111a24;color:#b1d3d9}
QSlider {background:transparent}
QStackedWidget {background:transparent}
"""


def row(layout,*items):
    line=QHBoxLayout()
    line.setSpacing(7)
    layout.addLayout(line)
    for item in items:
        if item is None:
            line.addStretch()
        else:
            line.addWidget(item)
    return line


def card(layout,stretch=0,padding=13):
    frame=QFrame()
    frame.setObjectName('card')
    layout.addWidget(frame,stretch)
    col=QVBoxLayout(frame)
    col.setSpacing(9)
    col.setContentsMargins(padding,padding,padding,padding)
    return col


def btn(text,fn=None,style='',image=None):
    item=button(text,fn or (lambda:None),style)
    if fn is None:
        item.setEnabled(False)
    if image:
        item.setIcon(icon(image))
        item.setIconSize(QSize(16,16))
    item.setFocusPolicy(Qt.NoFocus)
    return item


def choices(parent,titles,slot,style='choice',current=0):
    group=QButtonGroup(parent)
    buttons=[]
    for i,title in enumerate(titles):
        b=btn(title,lambda on,index=i:slot(index),style)
        b.setCheckable(True)
        group.addButton(b,i)
        buttons.append(b)
        b.setChecked(i==current)
    return buttons


def combo(options):
    box=QComboBox()
    box.addItems(options)
    return box


def number(value,low,high):
    box=QSpinBox()
    box.setRange(low,high)
    box.setValue(value)
    return box


class Machine(Controls,QWidget):
    def __init__(self,laser=False):
        super().__init__()
        from main import logo
        self.setWindowIcon(QIcon(logo()))
        self.setStyleSheet(STYLE)
        self.resize(1440,900)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.laser=laser
        self.sample=True
        self.load_failed=False
        self.lines=[]
        self.moves=[]
        self.xyz=[0.,0.,0.]
        self.offset=[0.,0.,0.]
        self.step=1.
        self.timer=QTimer(self)
        self.timer.setInterval(65)
        self.timer.timeout.connect(self.advance)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        top=QFrame()
        top.setObjectName('top')
        layout.addWidget(top)
        bar=QVBoxLayout(top)
        bar.setContentsMargins(16,11,16,11)
        logo_label=label('')
        logo_label.setPixmap(logo().scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.modes=choices(self,['Фрезер','Лазер'],self.switch,current=int(laser))
        self.modes[1].setProperty('laser',True)
        for b,img in zip(self.modes,['tools','crosshair']):
            b.setIcon(icon(img))
            b.setMinimumWidth(94)
        self.port=combo([])
        self.port.setMinimumWidth(128)
        self.port.setEditable(True)
        self.port.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.port.setMaximumWidth(185)
        self.port.setFocusPolicy(Qt.ClickFocus)
        self.ports()
        self.baud=combo(['115200','57600','38400','9600','230400'])
        self.connection=btn('Подключить',self.connect_uart)
        self.status_label=label('●  Офлайн','warning')
        self.refresh_ports=btn('',self.ports,'','arrow-clockwise')
        row(bar,logo_label,label('PCB Workshop','brand'),label('  /  Станок     ','muted'),
            *self.modes,None,label('UART','caption'),self.port,self.refresh_ports,
            self.baud,self.connection,self.status_label)
        body=QHBoxLayout()
        body.setContentsMargins(12,12,12,10)
        body.setSpacing(12)
        layout.addLayout(body,1)
        left=QVBoxLayout()
        left.setSpacing(10)
        body.addLayout(left,1)
        self.workspace(left)
        self.console(left)
        scroll=QScrollArea()
        scroll.setFixedWidth(342)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pane=QWidget()
        scroll.setWidget(pane)
        body.addWidget(scroll)
        right=QVBoxLayout(pane)
        right.setContentsMargins(0,0,0,0)
        right.setSpacing(10)
        self.controls(right)
        right.addStretch()
        foot=QHBoxLayout()
        foot.setContentsMargins(19,0,18,9)
        layout.addLayout(foot)
        self.status_text=label('','muted')
        self.hint=label('','muted')
        foot.addWidget(label('GRBL 1.1','caption'))
        foot.addWidget(self.status_text)
        foot.addStretch()
        foot.addWidget(self.hint)
        self.init_controller()
        self.switch(int(laser))
        self.setFocus()

    def ports(self):
        value=self.port.currentText()
        self.port.clear()
        self.port.lineEdit().setPlaceholderText('Выбрать порт')
        try:
            from PyQt5.QtSerialPort import QSerialPortInfo
            self.port.addItems([p.systemLocation() for p in QSerialPortInfo.availablePorts()])
        except ImportError:
            self.port.addItems(sorted(str(p) for name in ('ttyUSB*','ttyACM*') for p in Path('/dev').glob(name)))
        if value:
            self.port.setEditText(value)

    def workspace(self,left):
        v=card(left,1,10)
        self.name=label('','heading')
        self.name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.play=btn('▶  Просмотр',self.toggle,'start')
        self.count=label('','smallnum')
        self.open_btn=btn('Открыть УП',self.open_file,'','folder2-open')
        self.start_btn=btn('Пуск',self.start_job,'start')
        self.outline_btn=btn('Обход',self.frame_job)
        self.pause_btn=btn('Ⅱ  Пауза',self.pause_job)
        row(v,self.open_btn,self.name,self.play,self.outline_btn,self.start_btn,
            self.pause_btn,btn('■  Стоп',self.stop_job,'stop')).setStretch(1,1)
        self.plan=Plan()
        self.plan.setFocusPolicy(Qt.ClickFocus)
        self.plan.cursorXY.connect(lambda x,y:self.cursor_text.setText(f'X {x:.2f}   Y {y:.2f}'))
        v.addWidget(self.plan,1)
        self.cursor_text=label('X 0.00   Y 0.00','smallnum')
        self.size_text=label('','muted')
        self.traces=label('')
        show=self.show_rapids=QCheckBox('Холостой ход')
        show.setChecked(True)
        show.toggled.connect(self.rapid)
        view=btn('3D',self.toggle_view,'choice')
        view.setCheckable(True)
        row(v,self.traces,show,self.size_text,None,self.cursor_text,view,
            btn('Вписать',self.plan.fit,'tab','arrows-fullscreen'))
        self.position=QSlider(Qt.Horizontal)
        self.position.valueChanged.connect(self.seek)
        self.speed_box=self.speed_label()
        row(v,self.count,self.position,self.speed_box)

    def toggle_view(self,on):
        self.plan.set_3d(on)
        self.cursor_text.setVisible(not on)

    def speed_label(self):
        box=combo(['×1','×5','×20','×100'])
        box.currentIndexChanged.connect(lambda i:setattr(self,'speed',(1,5,20,100)[i]))
        self.speed=1
        return box

    def console(self,left):
        v=card(left,0,9)
        self.pages=QStackedWidget()
        self.tabs=choices(self,['Консоль MDI','Код УП','Карта высот','GRBL','Макросы'],self.page,'tab')
        row(v,*self.tabs,None,btn('Очистить',lambda:self.log.clear(),'tab'))
        self.pages.setFixedHeight(124)
        v.addWidget(self.pages)
        console=QWidget()
        col=QVBoxLayout(console)
        col.setContentsMargins(0,0,0,0)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        col.addWidget(self.log)
        self.mdi=QLineEdit()
        self.mdi.setPlaceholderText('Черновик команды MDI   ·   без отправки')
        self.mdi.returnPressed.connect(lambda:self.manual())
        self.send_mdi=btn('Отправить',lambda:self.manual())
        line=row(col,label('MDI','chip'),self.mdi,btn('В журнал',self.draft),self.send_mdi)
        line.setStretch(1,1)
        self.pages.addWidget(console)
        self.code=QPlainTextEdit()
        self.code.setReadOnly(True)
        self.pages.addWidget(self.code)
        probe=QWidget()
        col=QVBoxLayout(probe)
        self.nx=number(7,2,40)
        self.ny=number(5,2,40)
        self.nx.valueChanged.connect(self.grid)
        self.ny.valueChanged.connect(self.grid)
        self.probe_count=label('','chip')
        row(col,label('Сетка по границам УП'),label('X'),self.nx,label('Y'),self.ny,self.probe_count,None)
        self.compensate=QCheckBox('Компенсация Z')
        self.probe_speed=number(30,1,500)
        self.scan=btn('Промерить',lambda:self.probe_dialog(True))
        row(col,label('Подача Z, мм/мин'),self.probe_speed,self.scan,self.compensate,None)
        self.map_info=label('Карты нет. Промер по границам УП.','muted')
        col.addWidget(self.map_info)
        self.pages.addWidget(probe)
        settings=QWidget()
        col=QVBoxLayout(settings)
        self.read_settings=btn('Прочитать $$',lambda:self.submit('Чтение',['$$','$G']))
        self.edit_settings=btn('Настроить…',self.settings_dialog)
        self.unlock=btn('Снять Alarm',lambda:self.submit('Разблокировка',['$X'],'Положение проверено? Снять блокировку GRBL?'))
        row(col,self.read_settings,self.edit_settings,self.unlock,None)
        self.mode_info=label('','smallnum')
        col.addWidget(self.mode_info)
        col.addWidget(label('Выбор режима не меняет $32. Установите $13=0 для координат в мм.','muted'))
        self.pages.addWidget(settings)
        macros=QWidget()
        col=QVBoxLayout(macros)
        self.macros=combo([])
        self.macros.setMinimumWidth(140)
        self.run_macro=btn('Выполнить',lambda:self.manual(True))
        row(col,self.macros,btn('Создать / изменить',self.edit_macro),self.run_macro,None)
        col.addWidget(label('Макросы хранятся локально. Перед выполнением проверьте список команд.','muted'))
        self.pages.addWidget(macros)

    def controls(self,right):
        v=card(right)
        self.coord_label=label('','chip')
        row(v,label('Координаты','heading'),None,self.coord_label)
        row(v,label('       РАБОЧИЕ','caption'),None,label('МАШИННЫЕ      НОЛЬ','caption'))
        self.work=[]
        self.absolute=[]
        for i,col in enumerate(['#ff8b91','#70e7c4','#82baff']):
            axis=label('XYZ'[i],'mode')
            axis.setStyleSheet(f'color:{col}')
            a,b=label('','readout'),label('','smallnum')
            self.work.append(a)
            self.absolute.append(b)
            row(v,axis,a,None,b,btn('0 '+'XYZ'[i],lambda _,k=i:self.zero([k]),'zero'))
        self.home_btn=btn('База',lambda:self.submit('База',['$H','$G'],'Запустить поиск базы по концевикам?'))
        row(v,btn('Обнулить XY',lambda:self.zero([0,1]),'','crosshair'),
            btn('Ноль XYZ',lambda:self.zero(range(3))),self.home_btn)
        self.inputs=label('','muted')
        self.probe_btn=btn('Щуп Z',lambda:self.probe_dialog(False))
        row(v,self.inputs,None,self.probe_btn)
        v=card(right)
        self.jog_box=v.parentWidget()
        self.keys=QCheckBox('Клавиатура')
        self.keys.toggled.connect(lambda _:self.setFocus())
        row(v,label('Перемещение','heading'),label('JOG','caption'),None,self.keys)
        grid=QGridLayout()
        grid.setSpacing(5)
        v.addLayout(grid)
        for i,title in enumerate(['↖','Y +','↗','X −','◎','X +','↙','Y −','↘']):
            x,y=i%3-1,1-i//3
            key=self.jog_button(title,(x,y,0)) if x or y else btn('■',self.cancel_motion,'move')
            grid.addWidget(key,i//3,i%3)
        grid.setColumnMinimumWidth(3,7)
        for i,title in enumerate(['Z +','Z','Z −']):
            if i==1:
                grid.addWidget(label('  Z  ','chip'),i,4,Qt.AlignCenter)
            else:
                grid.addWidget(self.jog_button(title,(0,0,1-i)),i,4)
        for j in (0,1,2,4):
            grid.setColumnStretch(j,1)
        self.steps=[.01,.1,1,5,10]
        row(v,label('Шаг, мм','muted'),*choices(self,[str(n) for n in self.steps],
                lambda i:setattr(self,'step',self.steps[i]),current=2))
        self.feed=number(500,1,10000)
        self.continuous=QCheckBox('Непрерывно')
        self.continuous.toggled.connect(lambda _:self.setFocus())
        row(v,self.continuous,None,label('мм/мин','muted'),self.feed)
        v=card(right)
        self.power_title=label('','heading')
        self.power_type=label('','chip')
        row(v,self.power_title,None,self.power_type)
        self.power=QSlider(Qt.Horizontal)
        self.amount=label('','smallnum')
        self.power.valueChanged.connect(self.power_value)
        row(v,self.power,self.amount)
        self.aim_btn=btn('Прицел · 1 с',self.aim_laser,'','crosshair')
        self.lit_frame=QCheckBox('Обход с лучом · S1')
        self.lit_frame.toggled.connect(self.frame_label)
        v.addWidget(self.lit_frame)
        self.enable=btn('Включить',self.spindle)
        self.off=btn('M5',lambda:self.submit('Выключить',['M5']))
        self.reset_btn=btn('Сброс',self.stop_job,'stop')
        row(v,self.enable,self.aim_btn,self.off,self.reset_btn)
        self.adjust=btn('Коррекции',self.overrides)
        self.feedback=label('','muted')
        v.addWidget(self.feedback)
        v.addWidget(self.adjust)
        self.output=label('','muted')
        v.addWidget(self.output)
        v=card(right)
        self.frame=label('','mono')
        self.frame.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.percent=label('','chip')
        row(v,label('Текущий кадр','heading'),None,self.percent)
        v.addWidget(self.frame)
        self.extent=label('','smallnum')
        v.addWidget(self.extent)

    def cancel_motion(self):
        if self.held:
            self.release_jog()
        else:
            self.c.cancel_jog()

    def jog_button(self,title,direction):
        key=btn(title,lambda:None,'move')
        key.pressed.connect(lambda:self.jog_down(direction))
        key.released.connect(self.release_jog)
        return key

    def power_value(self,n):
        self.amount.setText(f'S {n}')

    def switch(self,index):
        self.pause()
        self.laser=bool(index)
        self.modes[index].setChecked(True)
        self.plan.laser=self.laser
        self.show_rapids.setChecked(not self.laser)
        self.power.setVisible(not self.laser)
        self.amount.setVisible(not self.laser)
        self.power_title.setText('Мощность лазера' if self.laser else 'Шпиндель')
        self.power_type.setText('S1  ·  $32=1' if self.laser else 'M3  ·  $32=0')
        self.power.setRange(0,1000)
        self.power.setValue(0)
        self.power_value(0)
        self.enable.setVisible(not self.laser)
        self.aim_btn.setVisible(self.laser)
        self.lit_frame.setVisible(self.laser)
        self.lit_frame.setChecked(False)
        self.frame_label()
        self.drop_map()
        self.tabs[2].setEnabled(not self.laser)
        if self.laser and self.pages.currentIndex()==2:
            self.page(0)
        self.traces.setText('━  Засветка' if self.laser else '━  Рабочий ход')
        self.traces.setStyleSheet('color:'+('#ffba62' if self.laser else '#59e2bf'))
        if self.sample:
            self.load(example(self.laser),'Пример  /  '+('Лазер' if self.laser else 'Фрезерование'),True)
        else:
            self.log.appendPlainText('Изменён только вид. Загруженная УП осталась без изменений.')
            self.plan.update()

        self.sync()

    def rapid(self,on):
        self.plan.rapid=on
        self.plan.update()

    def page(self,index):
        self.pages.setCurrentIndex(index)
        if index==1 and self.position.value():
            self.highlight(self.moves[self.position.value()-1][0])
        self.tabs[index].setChecked(True)
        self.grid()

    def grid(self):
        if self.surface and (self.nx.value(),self.ny.value())!=(self.surface.nx,self.surface.ny):
            self.drop_map()
        x,y=self.nx.value(),self.ny.value()
        self.probe_count.setText(f'{x*y} точек')
        self.plan.probe=(x,y) if self.pages.currentIndex()==2 else None
        self.plan.update()

    def draft(self):
        if self.mdi.text().strip():
            self.log.appendPlainText('Черновик  ›  '+self.mdi.text())
            self.mdi.clear()

    def update_position(self):
        for i,value in enumerate(self.xyz):
            self.work[i].setText(f'{value-self.offset[i]:.3f}')
            self.absolute[i].setText(f'{value:.3f}')
        self.plan.z=self.xyz[2]-self.offset[2]
        self.plan.tool=QPointF(self.xyz[0]-self.offset[0],self.xyz[1]-self.offset[1])
        self.plan.update()

    def zero(self,axes):
        if self.c.port:
            self.zero_controller(axes)
            return
        self.pause()
        for i in axes:
            self.offset[i]=self.xyz[i]
        self.update_position()
        self.log.appendPlainText('Модель  ›  Ноль '+' '.join('XYZ'[i] for i in axes))

    def jog(self,x,y,z,distance=None):
        step=self.step if distance is None else distance
        if self.c.port:
            self.c.jog([step*d for d in (x,y,z)],self.feed.value())
            return
        self.pause()
        self.xyz=[p+step*d for p,d in zip(self.xyz,(x,y,z))]
        self.update_position()

    def seek(self,i):
        if self.c.port:return
        n,point=(self.moves[i-1][0],self.moves[i-1][3]) if i else (0,(0.,0.,0.))
        self.xyz=[v+d for v,d in zip(point,self.offset)]
        self.frame.setText(self.lines[n-1] if n else 'Начало программы')
        self.percent.setText(f'{i/len(self.moves):.0%}')
        self.count.setText(f'Строка  {n} / {len(self.lines)}')
        self.update_position()
        if n and self.pages.currentWidget()==self.code:
            self.highlight(n)

    def highlight(self,n):
        cursor=self.code.textCursor()
        cursor.setPosition(self.code.document().findBlockByNumber(n-1).position())
        cursor.select(cursor.LineUnderCursor)
        self.code.setTextCursor(cursor)

    def advance(self):
        self.position.setValue(self.position.value()+self.speed)
        if self.position.value()==self.position.maximum():
            self.pause()

    def pause(self):
        self.timer.stop()
        self.play.setEnabled(not self.c.task)

    def stop(self):
        self.pause()
        self.position.setValue(0)
        self.seek(0)

    def toggle(self):
        if self.c.port:
            self.preview_connected()
            return
        if self.position.value()==self.position.maximum():
            self.stop()
        self.timer.start()
        self.play.setEnabled(False)

    def load(self,data,name,sample=False,requested=None):
        if self.held or (self.c.port and not self.c.ready):
            self.problem("Дождитесь Idle перед заменой УП.")
            return
        self.pause()
        try:
            lines,moves=parse(data)
        except ValueError as exc:
            self.load_failed=True
            self.sync()
            self.problem('Загрузка не удалась. Пуск заблокирован до открытия УП. '+str(exc))
            return
        self.drop_map()
        self.load_failed=False
        self.sample=sample
        if not sample:
            if b'GRBL 1.1' in data[:100]:
                requested=b'LASER' in data[:100]
            if requested is not None and requested!=self.laser:
                self.switch(int(requested))
        if not self.c.port:
            self.offset=[0.,0.,0.]
        self.lines,self.moves=lines,moves
        self.name.setText(name)
        self.plan.load(moves,lines)
        r=self.plan.bounds
        self.size_text.setText(f'{r.width():g} × {r.height():g} мм')
        self.extent.setText(f'X   {r.left():.2f} … {r.right():.2f} мм\nY   {r.top():.2f} … {r.bottom():.2f} мм')
        self.position.setRange(0,len(moves))
        self.code.setPlainText('\n'.join(lines))
        self.stop()
        self.sync()
        self.count.setText(f'Строк  {len(lines)}')
        self.percent.setText('0%')
        self.frame.setText('Начало программы')
        self.log.appendPlainText('Открыто   ›  '+name)
        self.log.appendPlainText(f'УП        ›  {len(lines)} строк   ·   {len(moves)} перемещений   ·   мм / G90')

        return True

    def open_file(self):
        self.release_jog()
        path,_=QFileDialog.getOpenFileName(self,'Открыть УП','','G-code (*.nc *.gcode *.tap *.ngc);;Все файлы (*)')
        if path:
            self.read(path)

    def read(self,path):
        try:
            with open(path,'rb') as f:
                self.load(f.read(MAX_BYTES+1),Path(path).name)
        except OSError as exc:
            self.load_failed=True
            self.sync()
            QMessageBox.warning(self,'Ошибка чтения',str(exc))

    def dragEnterEvent(self,event):
        urls=event.mimeData().urls()
        if len(urls)==1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self,event):
        self.read(event.mimeData().urls()[0].toLocalFile())


def machine_window(args):
    from machine_link import station
    return station(args,Machine)
