"""Desktop controls shared between the project and the start page."""
from functools import lru_cache
from pathlib import Path
from zipfile import ZipFile
from PyQt5.QtCore import Qt,QSize,QEvent,QObject,QTimer
from PyQt5.QtGui import QIcon,QPixmap
from PyQt5.QtWidgets import (QWidget,QFrame,QToolButton,QHBoxLayout,QVBoxLayout,
    QSplitter,QStackedWidget,QSizePolicy,QLabel,QDialog,QListWidget,QFormLayout,QCheckBox,
    QMenu,QComboBox,QDoubleSpinBox,QFileDialog,QLineEdit)
from dialogs import button,label,warn


@lru_cache(None)
def icon(name):
    path='icons/'+name+'.svg'
    if hasattr(__loader__,'archive'):
        with ZipFile(__loader__.archive) as z:data=z.read(path)
    else:data=(Path(__file__).parent/path).read_bytes()
    result=QIcon()
    for state,color in [(QIcon.Off,b'#c8d8e6'),(QIcon.On,b'#72efd0')]:
        pix=QPixmap()
        svg=data.replace(b'currentColor',color).replace(b'="16"',b'="64"',2)
        if not pix.loadFromData(svg,'SVG'):raise RuntimeError('Не удалось прочитать '+path)
        result.addPixmap(pix,QIcon.Normal,state)
    return result


class NoHints(QObject):
    def eventFilter(self,obj,event):
        return event.type()==QEvent.ToolTip


class Toolbar(QFrame):
    def __init__(self,w,header):
        super().__init__()
        self.setObjectName('cad')
        self.row=QHBoxLayout(self)
        self.row.setSpacing(2)
        self.row.setContentsMargins(10,4,10,5)
        self.buttons=[]
        self.modes={}
        self.view=self.tool('Вид','aspect-ratio',None,layout=self.row)
        self.view.setObjectName('workspace')
        self.view.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.view.setIconSize(QSize(25,25))
        self.view.setFixedWidth(148)
        self.view.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding)
        menu=self.menu(self.view)
        self.views={}
        for key,title,img in [('', 'Вид','aspect-ratio'),('inspect','BoardView','cpu'),('assembly','Монтаж','motherboard')]:
            action=menu.addAction(icon(img),title,lambda checked=False,k=key:w.set_mode(k))
            action.setCheckable(True)
            self.views[key]=action
            if key:self.modes[key]=action
        menu.addSeparator()
        self.calibration=menu.addAction(icon('sliders'),'Калибровка',w.open_calibration)
        self.divider()
        for key,text,image in [('measure','Линейка','rulers'),('text','Текст','fonts'),('zero','Ноль XY','crosshair'),
                ('via','Пайка Via','record-circle')]:
            self.modes[key]=self.tool(text,image,lambda on,k=key:w.set_mode(k if on else ''),True)
        self.divider()
        self.mirror=self.tool('Зеркало','arrow-left-right',w.mirror_view,True)
        self.blank=self.tool('Рамка','bounding-box',None,True)
        self.blank.toggled.connect(w.blank_view)
        self.stock=self.tool('Настройки проекта','box-seam',w.stock_dialog)
        self.row.addStretch()
        self.divider()
        self.tool('Панель','grid-3x2-gap',w.panel_dialog)
        self.tool('Печать и CAM','printer',lambda:w.fabrication())
        from machine_link import launch
        self.tool('Станок','sliders',lambda:launch(w))
        self.tool('Свёрла','tools',w.tools_dialog)
        self.export=self.tool('Экспорт','download',None)
        menu=self.menu(self.export)
        menu.addAction(icon('aspect-ratio'),'PNG  ·  Текущий вид',lambda:w.save_view('PNG'))
        menu.addAction(icon('files'),'PDF  ·  Цветной вектор',lambda:w.save_view('PDF'))
        menu.addSeparator()
        menu.addAction(icon('bounding-box'),'DXF  ·  Чертёж',w.dxf_dialog)
        self.divider()
        self.left=self.tool('Слева','layout-sidebar',lambda:w.layout_ui.toggle(0),True)
        self.right=self.tool('Справа','layout-sidebar-reverse',lambda:w.layout_ui.toggle(1),True)
        self.divider(header)
        self.full=self.tool('На весь экран','arrows-fullscreen',w.fullscreen,True,header)
        self.settings=self.tool('Настройки программы','gear',w.settings,layout=header)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.compact=False
        self.metrics=None

    def menu(self,button):
        menu=QMenu(button)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.InstantPopup)
        return menu

    def show_mode(self,key):
        current=self.views.get(key,self.views[''])
        for action in self.views.values():action.setChecked(action is current)
        self.view.setText(current.text())
        self.view.setIcon(current.icon())
        self.view.setAccessibleName('Режим работы · '+current.text())

    def tool(self,text,image,slot,check=False,layout=None):
        b=QToolButton()
        b.setText(text)
        b.setAccessibleName(text)
        b.setIcon(icon(image))
        b.setIconSize(QSize(21,21))
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        b.setCheckable(check)
        b.setFocusPolicy(Qt.NoFocus)
        if slot:b.clicked.connect(slot)
        if layout is None:
            self.buttons.append(b)
            layout=self.row
        else:b.setToolButtonStyle(Qt.ToolButtonIconOnly)
        layout.addWidget(b)
        return b

    def divider(self,layout=None):
        if layout is None:layout=self.row
        line=QFrame()
        line.setObjectName('divider')
        line.setFixedSize(1,30)
        layout.addSpacing(4)
        layout.addWidget(line)
        layout.addSpacing(4)

    def adapt(self):
        style=Qt.ToolButtonIconOnly if self.compact or self.width()<self.required else Qt.ToolButtonTextUnderIcon
        for b in self.buttons:b.setToolButtonStyle(style)
        self.setFixedHeight(46 if style==Qt.ToolButtonIconOnly else 66)
        self.row.invalidate()

    def measure(self):
        metrics=tuple(b.text() for b in self.buttons)
        if metrics==self.metrics:return self.adapt()
        self.metrics=metrics
        for b in self.buttons:b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.row.invalidate()
        self.required=self.row.sizeHint().width()+8
        self.adapt()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'required'):self.adapt()


class Layout:
    """One splitter, with a single active page on either side in all modes."""
    def __init__(self,w,center):
        self.w=w
        self.db=w.prefs.db
        self.split=QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(5)
        self.panes=[]
        for pages in [(w.left_scroll,w.inspector.left,w.assembly.left),
                      (w.right_scroll,w.inspector.right,w.assembly.right)]:
            stack=QStackedWidget()
            for page in pages:stack.addWidget(page)
            stack.setMinimumWidth(250 if not self.panes else 275)
            stack.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
            self.panes.append(stack)
        self.center=center
        for widget in [self.panes[0],center,self.panes[1]]:self.split.addWidget(widget)
        self.hidden=False
        self.sides=[self.db.value('layout/'+k,True,type=bool) for k in ('left','right')]
        self.swapped=self.db.value('layout/swap',False,type=bool)
        self.widths=[self.db.value('layout/'+k,d,type=int) for k,d in [('tools',272),('properties',288)]]
        self.split.splitterMoved.connect(self.save_widths)
        self.apply()

    def save_widths(self,*_):
        for i,pane in enumerate(self.panes):
            if not pane.isHidden():
                self.widths[i]=pane.width()
                self.db.setValue('layout/'+('tools','properties')[i],pane.width())

    def apply(self):
        ordered=self.panes[::-1] if self.swapped else self.panes
        if self.split.widget(0)!=ordered[0]:
            self.split.insertWidget(0,ordered[0])
            self.split.insertWidget(1,self.center)
        for i,(pane,btn) in enumerate(zip(ordered,(self.w.toolbar.left,self.w.toolbar.right))):
            show=self.sides[i] and not self.hidden
            pane.setVisible(show)
            btn.setChecked(show)
        a,b=self.widths[::-1] if self.swapped else self.widths
        space=self.split.width()
        if self.split.isVisible():
            if ordered[0].isHidden():a=0
            if ordered[1].isHidden():b=0
        self.split.setSizes([a,max(1,space-a-b-10),b])
        self.split.setStretchFactor(1,1)
        self.w.toolbar.compact=self.db.value('ui/compact',False,type=bool)
        self.w.toolbar.measure()

    def switch(self,mode):
        for stack in self.panes:stack.setCurrentIndex({'inspect':1,'assembly':2}.get(mode,0))

    def toggle(self,i):
        if self.hidden:
            self.sides=[False,False]
            self.hidden=False
        self.sides[i]=not self.sides[i]
        self.store()

    def toggle_all(self):
        if not any(self.sides):
            self.sides=[True,True]
            self.store()
        else:
            self.hidden=not self.hidden
            self.apply()
        self.w.board.setFocus()

    def store(self):
        for k,v in zip(('left','right','swap'),[*self.sides,self.swapped]):
            self.db.setValue('layout/'+k,v)
        self.apply()


class Toast(QFrame):
    def __init__(self,owner,text):
        super().__init__(owner)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setObjectName('toast')
        row=QHBoxLayout(self)
        row.setContentsMargins(15,10,18,10)
        image=QLabel()
        image.setPixmap(icon('check-circle').pixmap(19,19,QIcon.Normal,QIcon.On))
        row.addWidget(image)
        msg=label('','toastText')
        msg.setText(msg.fontMetrics().elidedText(text,Qt.ElideMiddle,min(560,owner.width()-88)))
        row.addWidget(msg)
        self.adjustSize()
        self.move((owner.width()-self.width())//2,owner.height()-self.height()-46)
        self.show()
        self.raise_()
        QTimer.singleShot(2600,self.deleteLater)


def notify(owner,text):
    if not owner:return
    top=owner.window()
    while top.parentWidget():top=top.parentWidget().window()
    if not hasattr(top,'prefs') or not top.prefs.db.value('ui/toast',True,type=bool):return
    target=owner.window() if owner.isVisible() else top
    for old in target.findChildren(Toast,'toast',Qt.FindDirectChildrenOnly):old.hide()
    Toast(target,text)


class Settings(QDialog):
    def __init__(self,w):
        super().__init__(w)
        self.setWindowTitle('Настройки PCB Workshop')
        self.resize(710,425)
        root=QVBoxLayout(self)
        root.setContentsMargins(20,18,20,18)
        root.addWidget(label('Настройки программы','title'))
        body=QHBoxLayout()
        root.addLayout(body,1)
        nav=QListWidget()
        nav.setFixedWidth(185)
        nav.setIconSize(QSize(18,18))
        body.addWidget(nav)
        pages=QStackedWidget()
        body.addWidget(pages)
        nav.currentRowChanged.connect(pages.setCurrentIndex)
        def page(title,image):
            nav.addItem(title)
            nav.item(nav.count()-1).setIcon(icon(image))
            view=QWidget()
            pages.addWidget(view)
            form=QFormLayout(view)
            form.setSpacing(14)
            form.addRow(label(title,'title'))
            return form
        def check(text,on):
            b=QCheckBox(text)
            b.setChecked(on)
            form.addRow(b)
            return b
        db=w.prefs.db
        form=page('Интерфейс','sliders')
        self.compact=check('Только значки на панели инструментов',w.toolbar.compact)
        self.toast=check('Уведомления о выполненных действиях',db.value('ui/toast',True,type=bool))
        form.addRow(label('В узком окне подписи скрываются автоматически.','muted'))
        form=page('Компоновка','layout-sidebar')
        layout=w.layout_ui
        self.left=check('Показывать левую панель',layout.sides[0])
        self.right=check('Показывать правую панель',layout.sides[1])
        self.swap=check('Поменять панели местами',layout.swapped)
        self.reset=check('Вернуть стандартную ширину панелей',False)
        form.addRow(label('Ширину можно менять перетаскиванием границ.','muted'))
        form=page('Производство','tools')
        form.addRow(label('Заготовка для новых плат, мм','caption'))
        self.stock=[]
        for name,value in zip(('Ширина','Высота'),w.prefs.stock):
            field=QDoubleSpinBox()
            field.setRange(1,3000)
            field.setValue(value)
            self.stock.append(field)
            form.addRow(name,field)
        form.addRow('Толщина',label('1,6 мм','muted'))
        form=page('Файлы','folder2-open')
        form.addRow(label('Папка обмена EasyEDA','caption'))
        self.folder=QLineEdit(str(w.incoming.folder))
        form.addRow(self.folder,button('Выбрать…',lambda:self.choose(self.folder)))
        form.addRow(label('Начальная папка экспорта','caption'))
        self.output=QLineEdit(db.value('ui/output',str(Path.home())))
        form.addRow(self.output,button('Выбрать…',lambda:self.choose(self.output)))
        form=page('Клавиши','check2-square')
        for keys,desc in [('F11','Полный экран'),('Tab','Боковые панели на холсте'),('Ctrl+,','Настройки'),
                          ('B  /  M','BoardView  /  Монтаж'),('I  /  T','Линейка  /  Текст'),
                          ('F  /  Esc','Вписать плату  /  выйти из режима'),('Ctrl+F','Поиск в BoardView и монтаже'),
                          ('Ctrl+S  /  Ctrl+E','Сохранить  /  экспорт сверловки'),('Ctrl+Z  /  Ctrl+Y','Отменить  /  повторить')]:
            form.addRow(label(keys,'mono'),label(desc))
        nav.setCurrentRow(0)
        line=QHBoxLayout()
        root.addLayout(line)
        line.addStretch()
        line.addWidget(button('Отмена',self.reject))
        line.addWidget(button('Применить',self.accept,'primary'))

    def choose(self,field):
        path=QFileDialog.getExistingDirectory(self,'Выберите папку',field.text())
        if path:field.setText(path)

    def accept(self):
        w=self.parent()
        db=w.prefs.db
        output=Path(self.output.text()).expanduser()
        if not self.output.text().strip() or not output.is_dir():return warn(self,'Выберите существующую папку экспорта')
        path=Path(self.folder.text()).expanduser()
        if path!=w.incoming.folder:
            if not self.folder.text().strip() or not path.is_dir():return warn(self,'Выберите существующую папку')
            w.incoming.folder=path.resolve()
            db.setValue('incoming',str(w.incoming.folder))
            w.incoming.reset()
        db.setValue("ui/output",str(output.resolve()))
        w.prefs.stock=tuple(f.value() for f in self.stock)
        db.setValue('ui/compact',self.compact.isChecked())
        db.setValue('ui/toast',self.toast.isChecked())
        layout=w.layout_ui
        layout.swapped=self.swap.isChecked()
        layout.sides=[self.left.isChecked(),self.right.isChecked()]
        layout.hidden=False
        if self.reset.isChecked():
            layout.widths=[272,288]
            db.remove('layout/tools')
            db.remove('layout/properties')
        layout.store()
        w.prefs.store()
        if not w.project:w.home.refresh()
        super().accept()
        notify(w,'Настройки сохранены')
