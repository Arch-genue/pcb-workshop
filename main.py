#!/usr/bin/python3
import sys
import storage
import os
from pathlib import Path
from dataclasses import replace
from PyQt5.QtCore import Qt, QSignalBlocker, QTimer
from PyQt5.QtGui import QFont, QColor, QIcon, QPainter, QPen, QPixmap, QPalette
from PyQt5.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QVBoxLayout,QHBoxLayout,
    QFileDialog,QMessageBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
    QDoubleSpinBox,QSlider,QCheckBox,QButtonGroup,QShortcut,QScrollArea,QStackedWidget,QComboBox,QTabBar,QLineEdit,QColorDialog)
from cam import mark_path,outline,marking
from workspace import Preferences,Home,Tools,Stock
from board import Board,palette
from toolbar import Toolbar,Layout,Settings,NoHints,icon,notify
from boardview import Inspector
from assembly import Assembly
from project import Project,KINDS,STEPS,merge_tools
from dialogs import label,button,warn,Process,Files,Export

ROOT=Path(__file__).resolve().parent
FILTER='Платы (*.zip *.pcbwork *.drl *.DRL *.exc *.xln *.json);;Все файлы (*)'


def logo():
    pix=QPixmap(40,40)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#5bdfbf'))
    p.drawRoundedRect(1,1,38,38,10,10)
    p.setPen(QPen(QColor('#10272a'),3,Qt.SolidLine,Qt.RoundCap))
    for x,y in [(10,12),(30,28)]:
        p.drawEllipse(x-3,y-3,6,6)
    p.drawLine(13,12,29,12)
    p.drawLine(29,12,13,28)
    p.drawLine(13,28,27,28)
    p.end()
    return pix


def row(parent,*items):
    lay=QHBoxLayout()
    lay.setSpacing(7)
    for w in items:
        if w is None: lay.addStretch()
        else: lay.addWidget(w)
    parent.addLayout(lay)
    return lay


def panel(parent):
    frame=QFrame()
    frame.setObjectName('side')
    scroll=QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(frame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    parent.addWidget(scroll)
    v=QVBoxLayout(frame)
    v.setContentsMargins(15,18,15,16)
    v.setSpacing(9)
    return v


def rule(v):
    f=QFrame()
    f.setFixedHeight(1)
    f.setObjectName('divider')
    v.addWidget(f)


class LayerEye(QCheckBox):
    """Checkable layer row with an explicit visible/hidden indicator."""
    def paintEvent(self,event):
        from PyQt5.QtCore import QRectF
        from PyQt5.QtGui import QPainterPath
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(12,self.height()/2)
        checked=self.isChecked()
        ink=QColor('#71e6cc' if checked else '#8696a5' if self.isEnabled() else '#465565')
        painter.setPen(QPen(ink,1.45,Qt.SolidLine,Qt.RoundCap))
        eye=QPainterPath()
        eye.moveTo(-8,0)
        eye.cubicTo(-4,-7,4,-7,8,0)
        eye.cubicTo(4,7,-4,7,-8,0)
        painter.drawPath(eye)
        if checked:
            painter.setBrush(ink)
            painter.drawEllipse(QRectF(-1.8,-1.8,3.6,3.6))
        else:painter.drawLine(-7,6,7,-6)
        painter.resetTransform()
        painter.setPen(QColor('#e5eef5') if checked or self.underMouse() and self.isEnabled() else ink)
        painter.drawText(self.rect().adjusted(28,0,0,0),Qt.AlignLeft|Qt.AlignVCenter,self.text())

    def hitButton(self,pos):
        return self.rect().contains(pos)


class Window(QMainWindow):
    def __init__(self,path=None):
        super().__init__()
        self.setAcceptDrops(True)
        self.was_maximized=False
        self.setWindowIcon(QIcon(logo()))
        self.resize(1450,900)
        self.previews=[]
        self.project=None
        self.dirty=False
        root=QWidget()
        self.prefs=Preferences()
        self.stack=QStackedWidget()
        self.setCentralWidget(self.stack)
        self.stack.addWidget(root)
        self.home=Home(self,logo())
        self.stack.addWidget(self.home)
        from pcb_view import Preview
        self.preview3d=Preview(self)
        self.stack.addWidget(self.preview3d)
        self.calibration=None
        v=QVBoxLayout(root)
        v.setContentsMargins(0,0,0,0)
        v.setSpacing(0)
        header=QFrame()
        header.setObjectName('header')
        head=QHBoxLayout(header)
        head.setContentsMargins(17,12,17,12)
        head.setSpacing(4)
        brand=label('')
        brand.setPixmap(logo())
        self.name=label('','project')
        self.process=button('Производство',self.process_dialog)
        self.files=button('Файлы',self.file_dialog)
        self.manager_btn=button('Проект',self.manage,'light')
        from revisions import Incoming
        self.incoming=Incoming(self)
        self.autosave=QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.timeout.connect(self.save_draft)
        QShortcut('Ctrl+R',self,activated=self.manage)
        self.brand_text=label('PCB Workshop','brand')
        for w in [brand,self.brand_text,label('  /  ','muted'),self.name]:
            head.addWidget(w)
        self.pending=label('●  Не сохранено','pending')
        self.pending.hide()
        head.addWidget(self.pending)
        head.addStretch()
        home_button=button('На главную',self.go_home,'tab')
        home_button.setIcon(icon('house'))
        head.addWidget(home_button)
        self.name.setMaximumWidth(185)
        self.name.setMinimumWidth(55)
        for w,img in zip([self.manager_btn,self.files,self.process,button('Открыть…',self.open_dialog),button('Сохранить',self.save,'light')],
                         ['diagram-3','files','signpost-split','folder2-open','floppy']):
            w.setIcon(icon(img))
            head.addWidget(w)
        v.addWidget(header)
        self.board=Board()
        self.toolbar=Toolbar(self,head)
        self.modes=self.toolbar.modes
        self.mirror=self.toolbar.mirror
        self.blank=self.toolbar.blank
        v.addWidget(self.toolbar)
        self.board.menuRequested.connect(self.context_menu)
        self.board.inspectRequested.connect(lambda:self.set_mode("inspect"))
        self.board.zeroSelected.connect(self.set_zero)
        self.board.viaSelected.connect(self.mark_via)
        self.inspector=Inspector(self)
        self.board.inspector=self.inspector
        self.assembly=Assembly(self)
        self.board.assembly=self.assembly
        self.left_scroll=QStackedWidget()
        left=panel(self.left_scroll)
        self.toolcount=label('','chip')
        row(left,label('Свёрла','title'),None,self.toolcount)
        row(left,label('ВКЛ.   Ø, ММ','caption'),None,label('ОБЪЕКТОВ','caption'))
        self.tools=QTableWidget(0,3)
        self.tools.setShowGrid(False)
        self.tools.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tools.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tools.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tools.verticalHeader().hide()
        self.tools.horizontalHeader().hide()
        self.tools.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.tools.setColumnWidth(0,32)
        self.tools.setColumnWidth(2,59)
        self.tools.verticalHeader().setDefaultSectionSize(34)
        self.tools.itemChanged.connect(self.tool_change)
        self.tools.cellClicked.connect(self.tool_click)
        self.tools.setToolTip('Строка выделяет диаметр. Флажок включает группу в сверловку.')
        left.addWidget(self.tools)
        row(left,button('Включить все',lambda:self.all_enabled(True)),button('Снять',lambda:self.all_enabled(False)))
        rule(left)
        left.addWidget(label('ВЫБРАТЬ ПО ТИПУ','caption'))
        self.kinds={}
        for key in KINDS:
            btn=button('',lambda _,k=key:self.select({i for i,h in enumerate(self.project.holes) if h.kind==k}),'kind')
            self.kinds[key]=btn
            left.addWidget(btn)
        left.addStretch()
        self.merge=button('Объединить до 0,02 мм',self.merge_sizes)
        left.addWidget(self.merge)
        middle=QWidget()
        center=QVBoxLayout(middle)
        center.setContentsMargins(0,0,0,0)
        center.setSpacing(0)

        bar=QFrame()
        bar.setObjectName('bar')
        tabs=QHBoxLayout(bar)
        tabs.setContentsMargins(10,9,10,9)
        self.tabgroup=QButtonGroup(self)
        self.tabs={}
        for key,title in [('GTL','Верх'),('GBL','Низ'),('GTS','Маска ↑'),('GBS','Маска ↓'),('','Сверловка')]:
            tab=button(title,lambda _,k=key:self.layer(k),'tab')
            tab.setCheckable(True)
            self.tabgroup.addButton(tab)
            tabs.addWidget(tab)
            self.tabs[key]=tab
        tabs.addStretch()
        self.show3d=button('3D',self.open_3d,'light')
        self.show3d.setIcon(icon('box-seam'))
        tabs.addWidget(self.show3d)
        self.undo=button('↶',lambda:self.history(False),'arrow')
        self.redo=button('↷',lambda:self.history(True),'arrow')
        self.undo.setToolTip('Отменить  Ctrl+Z')
        self.redo.setToolTip('Повторить  Ctrl+Y')
        for btn,img,text in [(self.undo,'arrow-counterclockwise','Отменить'),(self.redo,'arrow-clockwise','Повторить')]:
            btn.setText('')
            btn.setAccessibleName(text)
            btn.setIcon(icon(img))
        tabs.addWidget(self.undo)
        tabs.addWidget(self.redo)
        center.addWidget(bar)
        center.addWidget(self.board,1)
        bottom=QFrame()
        bottom.setObjectName('bar')
        controls=QHBoxLayout(bottom)
        self.route=QCheckBox('Маршрут')
        self.route.toggled.connect(self.toggle_route)
        self.zoom=button('100 %',self.board.fit,'tab')
        self.zoom.setToolTip('Вписать плату в окно  F')
        self.zoom.setMinimumWidth(75)
        controls.addWidget(self.route)
        controls.addStretch()
        for w in [button('−',lambda:self.board.zoomBy(.8),'arrow'),self.zoom,button('+',lambda:self.board.zoomBy(1.25),'arrow'),button('Вписать',self.board.fit,'tab')]:
            controls.addWidget(w)
        center.addWidget(bottom)
        self.board.zoomed.connect(lambda n:self.zoom.setText(f'{n} %'))
        self.board.selection.connect(self.selection)
        self.right_scroll=QFrame()
        self.right_scroll.setObjectName('side')
        dock=QVBoxLayout(self.right_scroll)
        dock.setContentsMargins(0,7,0,0)
        self.side_tabs=QTabBar()
        self.side_tabs.setDrawBase(False)
        self.side_tabs.setObjectName('sideTabs')
        self.side_tabs.addTab('Слои')
        self.side_tabs.addTab('Сверловка')
        self.side_tabs.addTab('Текст')
        dock.addWidget(self.side_tabs)
        pages=QStackedWidget()
        dock.addWidget(pages)
        self.side_tabs.currentChanged.connect(pages.setCurrentIndex)
        self.build_layers(panel(pages))
        right=panel(pages)
        self.build_text(panel(pages))
        self.side_tabs.currentChanged.connect(self.dock_changed)
        right.addWidget(label('Сверловка','title'))
        self.summary=label('','numbers')
        right.addWidget(self.summary)
        self.counts=label('','muted')
        right.addWidget(self.counts)
        rule(right)
        self.selected=label('','caption')
        self.clear=button('Снять',lambda:self.select(set()),'flat')
        row(right,self.selected,None,self.clear)
        self.info=label('','description')
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(57)
        right.addWidget(self.info)
        self.gcopy=button('Копировать G92',self.copy_g92,'flat')
        self.reset_zero=button('Сброс XY',lambda:self.set_zero(None),'flat')
        row(right,self.gcopy,None,self.reset_zero)
        self.inventory=QComboBox()
        self.inventory.activated.connect(self.use_tool)
        right.addWidget(self.inventory)
        right.addWidget(label('Диаметр сверла, мм','muted'))
        self.sizebox=QDoubleSpinBox()
        self.sizebox.setDecimals(5)
        self.sizebox.setRange(.01,100)
        self.sizebox.setSingleStep(.05)
        self.apply=button('Задать',self.resize_selected)
        row(right,self.sizebox,self.apply)
        self.disable=button('Исключить из сверловки',self.toggle_selected)
        right.addWidget(self.disable)
        self.restore=button('Вернуть исходный размер',self.restore_selected,'flat')
        right.addWidget(self.restore)
        rule(right)
        self.percent=label('','chip')
        row(right,label('ПЕРЕКРЫТИЕ ПАЗОВ','caption'),None,self.percent)
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(10,85)
        self.slider.setTracking(False)
        self.slider.sliderMoved.connect(lambda n:self.percent.setText(f'{n} %'))
        self.slider.valueChanged.connect(self.change_overlap)
        right.addWidget(self.slider)
        self.slots=label('','muted')
        right.addWidget(self.slots)
        right.addStretch()
        self.export=button('Экспорт сверловки…',self.export_dialog,'primary')
        right.addWidget(self.export)
        self.layout_ui=Layout(self,middle)
        v.addWidget(self.layout_ui.split,1)
        QShortcut('F11',self,activated=self.fullscreen)
        QShortcut('Ctrl+,',self,activated=self.settings)
        QShortcut('Tab',self.board,activated=self.layout_ui.toggle_all,context=Qt.WidgetShortcut)
        foot=QFrame()
        foot.setObjectName('foot')
        bot=QHBoxLayout(foot)
        bot.setContentsMargins(17,7,17,7)
        self.status=label('','mono')
        self.board.status.connect(self.status.setText)
        self.hint=label('','muted')
        self.measure=label('','muted')
        bot.addWidget(self.measure)
        bot.addStretch()
        bot.addWidget(self.status)
        bot.addStretch()
        bot.addWidget(self.hint)
        v.addWidget(foot)
        from PyQt5.QtWidgets import QSizePolicy
        for widget in (self.measure,self.hint,self.status):
            widget.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.hint.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
        self.status.setAlignment(Qt.AlignCenter)
        for i in (0,2,4):bot.setStretch(i,4)
        self.letters=[]
        for seq,mode in [('I','measure'),('B','inspect'),('M','assembly'),('T','text')]:
            self.letters.append(QShortcut(seq,root,activated=lambda k=mode:self.set_mode(k) if self.project else None,
                                          context=Qt.WidgetWithChildrenShortcut))
        self.modes['measure'].setToolTip('I   ·   Shift — шаг 45°')
        for seq,fn in [('Ctrl+O',self.open_dialog),('Ctrl+S',self.save),('Ctrl+Shift+S',self.save_as),
                       ('Ctrl+Z',lambda:self.history(False)),('Ctrl+Y',lambda:self.history(True)),
                       ('Ctrl+E',self.export_dialog),('Ctrl+A',lambda:self.select(set(range(len(self.project.holes))))),
                       ('Esc',self.escape),('F',self.board.fit),('Delete',self.toggle_selected)]:
            shortcut=QShortcut(seq,self,activated=lambda f=fn,k=seq:self.shortcut(k,f))
            if seq in ('F','Delete','Ctrl+A','Ctrl+Z','Ctrl+Y'):
                shortcut.setParent(root)
                shortcut.setContext(Qt.WidgetWithChildrenShortcut)
                if seq=='F':self.fit_shortcut=shortcut
        QShortcut('Ctrl+F',self,activated=self.find_pin)
        QShortcut('Ctrl+L',self,activated=lambda:self.set_mode('measure') if self.project else None)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        self.go_home()
        if path:self.load(path)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'brand_text'):
            self.brand_text.setVisible(self.width()>=1220)

    def open_calibration(self):
        if self.calibration is None:
            from calibration import Calibration
            self.calibration=Calibration(self)
            self.stack.addWidget(self.calibration)
        self.calibration.refresh()
        self.stack.setCurrentWidget(self.calibration)

    def close_calibration(self):
        if self.stack.currentWidget()!=self.calibration:return
        self.stack.setCurrentWidget(self.stack.widget(0) if self.project else self.home)
        if self.project:self.board.setFocus()

    def open_3d(self):
        if not self.project:return
        try:self.preview3d.load(self.board)
        except ValueError as e:
            warn(self,e)
            return
        self.stack.setCurrentWidget(self.preview3d)
        self.preview3d.view.setFocus()

    def close_3d(self):
        if self.stack.currentWidget()!=self.preview3d:return
        self.stack.setCurrentIndex(0)
        self.preview3d.view.release()
        self.board.setFocus()

    def fullscreen(self):
        if self.isFullScreen():
            if self.was_maximized:self.showMaximized()
            else:self.showNormal()
        else:
            self.was_maximized=self.isMaximized()
            self.showFullScreen()
        self.toolbar.full.setChecked(self.isFullScreen())

    def settings(self):
        Settings(self).exec_()

    def context_menu(self,pos):
        from context_menu import board_menu
        self.popup=board_menu(self,pos)
        self.popup.popup(self.board.mapToGlobal(pos))

    def focus_changed(self,old,new):
        from PyQt5.QtWidgets import QLineEdit,QAbstractSpinBox
        for key in self.letters:key.setEnabled(not isinstance(new,(QLineEdit,QAbstractSpinBox)))
        self.fit_shortcut.setEnabled(not isinstance(new,QLineEdit))

    def go_home(self):
        self.close_3d()
        if not self.confirm():return
        self.project=None
        self.autosave.stop()
        self.incoming.reset()
        self.inspector.load(None)
        self.board.project=None
        self.board.route_key=None
        self.dirty=False
        self.stack.setCurrentWidget(self.home)
        self.home.refresh()
        self.setWindowTitle('PCB Workshop')

    def shortcut(self,seq,fn):
        if self.stack.currentWidget()==self.calibration:
            if seq=='Esc':return self.close_calibration()
            if seq not in ('Ctrl+O','Ctrl+S','Ctrl+Shift+S'):return
        if self.stack.currentWidget()==self.preview3d:
            if seq=='Esc':return self.close_3d()
            if seq not in ('Ctrl+O','Ctrl+S','Ctrl+Shift+S'):return
        if not self.project and seq!='Ctrl+O':return
        if self.board.mode=='assembly' and seq in ('Delete','Ctrl+A','Ctrl+E'):return
        if self.board.mode=='text' and seq in ('Delete','Ctrl+A'):
            if seq=='Delete':self.delete_mark()
            return
        if self.board.mode=='inspect' and seq in ('Ctrl+A','Delete','Ctrl+Z','Ctrl+Y','Ctrl+E'):
            return
        fn()

    def find_pin(self):
        self.close_calibration()
        self.close_3d()
        if self.board.mode=='assembly' and self.project:
            self.assembly.search.setFocus()
            self.assembly.search.selectAll()
            return
        if self.project and self.project.connectivity:
            self.set_mode('inspect')
            self.inspector.search.setFocus()
            self.inspector.search.selectAll()

    def escape(self):
        if self.board.mode=='inspect':
            if self.inspector.search.text():
                self.inspector.search.clear()
                self.board.setFocus()
                return
            if self.inspector.net or self.inspector.ref:
                self.inspector.clear()
                return
        self.set_mode('')
        self.select(set())

    def set_mode(self,key):
        self.close_calibration()
        self.close_3d()
        inspect=key=='inspect'
        assembly=key=='assembly'
        special=inspect or assembly
        if assembly and not self.modes['assembly'].isEnabled():return
        if inspect and not self.project.connectivity:return
        if key=='text' and not self.modes['text'].isEnabled():return
        self.toolbar.show_mode(key)
        self.layout_ui.switch(key)
        self.route.setVisible(not special and key!='via')
        self.undo.setVisible(not inspect)
        self.redo.setVisible(not inspect)
        for k,tab in self.tabs.items():
            tab.setVisible(not special or k in ('GTL','GBL'))
        if special and self.board.mode not in ('inspect','assembly'):
            self.before_inspect=self.board.layer
            self.board.layer='GBL' if self.board.layer in ('GBL','GBS') else 'GTL'
            self.tabs[self.board.layer].setChecked(True)
        elif not special and self.board.mode in ('inspect','assembly') and self.board.project is self.project:
            self.board.layer=self.before_inspect
            self.set_layers(self.board.shown)
        self.inspector.hover=None
        for k,w in self.modes.items():
            w.setChecked(k==key)
        self.board.hover=None
        self.board.mode=key
        self.board.text_pos=None
        if key in ('measure','zero') and 'DRL' not in self.board.shown:
            self.set_layers(self.board.shown|{'DRL'})
        if key=='text':
            self.side_tabs.setCurrentIndex(2)
            self.text_side.setCurrentIndex(int(self.board.layer in ('GBL','GBS')))
            self.mark_list.setCurrentIndex(0)
            self.text_input.setFocus()
            self.text_input.selectAll()
            self.update_draft()
        elif self.side_tabs.currentIndex()==2:
            self.side_tabs.setCurrentIndex(0)
        if assembly:
            self.assembly.refresh()
            ref=self.assembly.ref
            if ref:self.assembly.select(ref)
        if key in ('measure','assembly'):self.board.setFocus()
        self.board.ruler=[]
        self.hint.setText({'inspect':'Ctrl+F — поиск    Двойной щелчок — приблизить','measure':'Shift 45° · Alt без привязки · Esc выход',
                           'assembly':'Пробел — одна деталь    Shift+Пробел — группа',
                           'text':'Щелчок — поставить текст    Esc — выход',
                           'zero':'Выберите центр отверстия · Esc выход',
                           'via':'Жёлтые — осталось · ✓ — запаяно · Esc выход',
                           '':'Колесо — масштаб   ПКМ — сдвиг   Ctrl — добавить'}[key])
        self.board.update()

    def set_zero(self,i):
        self.change(origin=i)
        self.set_mode('')
        if i is not None:self.select({i})

    def copy_g92(self):
        if len(self.board.selected)!=1:return
        cmd=self.project.g92(next(iter(self.board.selected)))
        QApplication.clipboard().setText(cmd)
        notify(self,'Скопировано   '+cmd)

    def mark_via(self,i):
        self.change(soldered=self.project.soldered^frozenset([i]))

    def mirror_view(self,on):
        self.board.mirror=on
        self.board.pan.setX(-self.board.pan.x())
        self.board.update()

    def blank_view(self,on):
        self.board.blank=on
        self.board.fit()

    def stock_dialog(self):
        p=self.project
        d=Stock(self,p.stock if p else self.prefs.stock,p.name if p else None)
        if not d.exec_():return
        stock=tuple(f.value() for f in d.fields)
        if p:
            name=d.name.text().strip()
            resized=stock!=p.stock
            self.change(stock=stock,name=name,job=dict(p.job,project=name))
            if resized:
                self.blank.setChecked(True)
                self.board.fit()
        else:
            self.prefs.stock=stock
            self.prefs.store()
            self.home.refresh()

    def tools_dialog(self):
        if Tools(self).exec_() and self.project:self.refresh()

    def use_tool(self,index):
        if index>0:
            self.sizebox.setValue(self.prefs.tools[index-1][1])
            self.resize_selected()

    def dxf_dialog(self):
        from dialogs import DxfDialog
        DxfDialog(self).exec_()

    def title(self):
        if self.stack.currentWidget()==self.preview3d:self.preview3d.update_title()
        title=self.project.name+(' *' if self.dirty else '')
        self.pending.setVisible(self.dirty)
        self.brand_text.setVisible(self.width()>=1220)
        self.name.setText(title if len(title)<19 else title[:15]+"…"+(" *" if self.dirty else ""))
        p=self.project
        suffix=f'   /   Rev. {p.revision:02}' if p.token else ''
        if p.run:suffix+=f'   /   №{p.run:04}   {p.status}'
        self.setWindowTitle(title+suffix+' — PCB Workshop')

    def load(self,path,revision=None,run=None):
        try:
            project=Project(path,self.prefs.stock,revision=revision,run=run)
            restored=False
            pending=storage.recovery(project) if project.token else None
            if pending:
                answer=QMessageBox.question(self,'Восстановление','Есть несохранённые изменения. Восстановить их?',
                    QMessageBox.Yes|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Yes)
                if answer==QMessageBox.Cancel:return False
                if answer==QMessageBox.Yes:
                    project=Project(path,revision=pending[0],run=pending[1],draft=pending[2])
                    restored=True
                else:storage.draft(project,True)
        except Exception as e:
            warn(self,f'Не удалось открыть {Path(path).name}\n{e}')
            return False
        self.autosave.stop()
        self.close_3d()
        self.project=project
        self.incoming.reset()
        self.stack.setCurrentIndex(0)
        self.prefs.remember(path,project)
        self.mirror.setChecked(False)
        self.board.mirror=False
        self.blank.setChecked(False)
        self.set_mode('')
        errors=self.board.load(project)
        self.inspector.load(project.connectivity)
        self.assembly.load()
        available=bool(project.raw_parts or project.placement or project.bom_rows)
        self.modes['assembly'].setEnabled(available)
        self.modes['assembly'].setToolTip('M   ·   Интерактивный монтаж и BOM' if available else 'Нужны данные компонентов из EasyEDA')
        try:self.board.text_edge=outline(self.board.layers)
        except ValueError:self.board.text_edge=None
        enabled=self.board.text_edge is not None
        self.modes['text'].setEnabled(enabled)
        self.side_tabs.setTabEnabled(2,enabled)
        self.modes['text'].setToolTip('T   ·   Надпись на шелкографии' if enabled else 'Для текста нужен замкнутый контур GKO')
        self.text_input.setText('PCB-{id}')
        self.text_height.setValue(1.2)
        self.mark_list.clear()
        self.modes['inspect'].setEnabled(bool(project.connectivity))
        self.modes['inspect'].setToolTip('B   ·   Контакты и цепи   Ctrl+F' if project.connectivity else
            'Откройте ZIP EasyEDA с FlyingProbeTesting.json. В Excellon нет цепей.')
        self.route.setChecked(False)
        for key,w in self.tabs.items():
            w.setEnabled(not key or key in self.board.layers)
        self.default_layer=next((k for k in ('GTL','GBL','GTS','GBS') if self.board.layers.get(k)),'')
        self.layer(self.default_layer)
        self.side_tabs.setCurrentIndex(0 if self.board.layers else 1)
        self.previous=[]
        self.future=[]
        self.dirty=restored
        self.saved_state=None if restored else self.snapshot()
        self.files.setEnabled(bool(project.files))
        self.status.clear()
        self.refresh()
        self.board.setFocus()
        if errors: warn(self,'Часть слоёв недоступна\n'+'\n'.join(errors))
        return True

    def dock_changed(self,index):
        if index==2 and self.board.mode!='text':self.set_mode('text')
        elif index!=2 and self.board.mode=='text':self.set_mode('')

    def build_text(self,layout):
        self.board.textPlaced.connect(self.place_mark)
        layout.addWidget(label('Текст на плате','title'))
        self.mark_list=QComboBox()
        self.mark_list.currentIndexChanged.connect(self.choose_mark)
        layout.addWidget(self.mark_list)
        self.text_side=QComboBox()
        self.text_side.addItems(['Верх   /   GTO','Низ   /   GBO'])
        self.text_side.currentIndexChanged.connect(self.update_draft)
        layout.addWidget(self.text_side)
        layout.addWidget(label('Надпись или шаблон','muted'))
        self.text_input=QLineEdit('PCB-{id}')
        self.text_input.setMaxLength(80)
        self.text_input.textChanged.connect(self.update_draft)
        self.text_input.returnPressed.connect(self.board.setFocus)
        layout.addWidget(self.text_input)
        self.text_height=QDoubleSpinBox()
        self.text_height.setRange(.3,20)
        self.text_height.setSingleStep(.1)
        self.text_height.setValue(1.2)
        self.text_height.valueChanged.connect(self.update_draft)
        row(layout,label('Высота, мм','muted'),self.text_height)
        rule(layout)
        self.serial=label('','chip')
        layout.addWidget(self.serial)
        self.text_tip=label('','description')
        self.text_tip.setWordWrap(True)
        layout.addWidget(self.text_tip)
        self.apply_text=button('Применить на месте',self.apply_mark)
        self.remove_text=button('Удалить надпись',self.delete_mark,'flat')
        layout.addWidget(self.apply_text)
        layout.addWidget(self.remove_text)
        layout.addStretch()
        layout.addWidget(button('Готово',lambda:self.set_mode(''),'primary'))

    def refresh_text(self):
        job=self.project.job
        self.serial.setText(('Экземпляр  ' if self.project.run else 'Старый номер  ' if job['serial'] else 'Предпросмотр  ')+marking(job,'{id}'))
        with QSignalBlocker(self.mark_list):
            current=self.mark_list.currentIndex()
            self.mark_list.clear()
            self.mark_list.addItem('＋  Новая надпись')
            for n,(side,x,y,pattern,h) in enumerate(job['marks'],1):
                title=marking(job,pattern)
                self.mark_list.addItem(f'{n}   {"↑" if side=="T" else "↓"}   {title[:18]}')
            self.mark_list.setCurrentIndex(current if 0<current<self.mark_list.count() else 0)
        self.update_draft()

    def choose_mark(self,index):
        if index>0:
            side,x,y,pattern,height=self.project.job['marks'][index-1]
            self.text_side.setCurrentIndex(int(side=='B'))
            self.text_input.setText(pattern)
            self.text_height.setValue(height)
            self.set_layers(self.board.shown|{'G'+side+'O'})
        self.update_draft()

    def draft_mark(self,x,y):
        return ['TB'[self.text_side.currentIndex()],round(x,4),round(y,4),
                self.text_input.text(),self.text_height.value()]

    def update_draft(self):
        if self.board.mode!='text' or self.project is None:return
        edit=self.mark_list.currentIndex()>0
        self.apply_text.setVisible(edit)
        self.remove_text.setVisible(edit)
        self.board.draft=None
        self.board.edit_index=self.mark_list.currentIndex()-1
        self.text_tip.setText('Щелчок переносит надпись. Чтобы изменить только текст или размер, примените на месте.'
                              if edit else 'Щёлкните на плате, чтобы поставить центр надписи. {id} подставит номер платы.')
        try:
            self.board.draft=mark_path(self.project.job,self.draft_mark(0,0))
        except ValueError:self.text_tip.setText('Введите видимый текст')
        self.board.update()

    def apply_mark(self):
        i=self.mark_list.currentIndex()-1
        if i>=0:self.place_mark(*self.project.job['marks'][i][1:3])

    def place_mark(self,x,y):
        job=self.project.job
        mark=self.draft_mark(x,y)
        try:
            if self.board.draft is None or not self.board.text_edge.contains(self.board.draft.translated(mark[1],mark[2])):
                raise ValueError('Проверьте текст и границы платы')
            marks=job['marks'].copy()
            i=self.mark_list.currentIndex()-1
            if i>=0:marks[i]=mark
            else:marks.append(mark)
            self.change(job=dict(job,marks=marks))
            self.set_layers(self.board.shown|{'G'+mark[0]+'O'})
            self.board.setFocus()
        except (ValueError,OSError) as exc:self.text_tip.setText(str(exc))

    def delete_mark(self):
        i=self.mark_list.currentIndex()-1
        if i<0:return
        job=self.project.job
        self.mark_list.setCurrentIndex(0)
        self.change(job=dict(job,marks=job['marks'][:i]+job['marks'][i+1:]))
        self.board.setFocus()

    def build_layers(self,layout):
        self.eyes={}
        self.solo={}
        self.swatches={}
        self.layer_count=label('','chip')
        row(layout,label('Видимость','title'),None,self.layer_count)
        self.colors={}
        for key,name in [('mask','Плата'),('silk','Шелкография')]:
            control=button(name,lambda _,k=key:self.pick_color(k),'tab')
            control.setToolTip('Выбрать цвет • '+name)
            self.colors[key]=control
        row(layout,*self.colors.values())
        for group,entries in [
            ('ВЕРХ  /  TOP',[('GTL','Медь'),('GTS','Окна маски'),('GTO','Шелкография')]),
            ('НИЗ  /  BOTTOM',[('GBL','Медь'),('GBS','Окна маски'),('GBO','Шелкография')]),
            ('ОБЩИЕ',[('GKO','Контур'),('DRL','Отверстия и пазы')])]:
            rule(layout)
            layout.addWidget(label(group,'caption'))
            for key,name in entries:
                eye=LayerEye(name)
                eye.setCursor(Qt.PointingHandCursor)
                eye.setMinimumWidth(eye.fontMetrics().horizontalAdvance(name)+30)
                eye.toggled.connect(lambda on,k=key:self.toggle_layer(k,on))
                eye.setToolTip(key+'   ·   Показать или скрыть слой')
                color=QFrame()
                color.setFixedSize(10,10)
                solo=button('Только',lambda _,k=key:self.set_layers({k}),'flat')
                solo.setToolTip('Оставить только этот слой')
                row(layout,color,eye,None,solo)
                self.eyes[key]=eye
                self.solo[key]=solo
                self.swatches[key]=color
        layout.addStretch()
        row(layout,button('Все',lambda:self.set_layers(set(self.eyes))),
            button('Скрыть',lambda:self.set_layers(set())),
            button('Сброс',lambda:self.layer(self.default_layer),'light'))

    def available_layers(self):
        keys={k for k,items in self.board.layers.items() if items}
        keys.update('G'+m[0]+'O' for m in self.project.job['marks'])
        return keys|{'DRL','GKO'}

    def pick_color(self,key):
        board=self.board
        dialog=QColorDialog(QColor(board.view_color(key)),self)
        dialog.setWindowTitle('Цвет платы' if key=='mask' else 'Цвет шелкографии')
        dialog.setOption(QColorDialog.DontUseNativeDialog)
        def preview(color):
            board.preview_colors[key]=color.name()
            board.update()
        dialog.currentColorChanged.connect(preview)
        accepted=dialog.exec_()
        board.preview_colors.pop(key,None)
        board.update()
        if accepted:
            self.change(job=dict(self.project.job,**{key:dialog.currentColor().name()}))
        dialog.deleteLater()

    def save_view(self,fmt):
        from dialogs import save_snapshot
        try:save_snapshot(self,fmt)
        except (OSError,ValueError) as e:warn(self,e)

    def sync_layers(self):
        available=self.available_layers()
        board=self.board
        board.shown=board.shown & available
        for key,control in self.colors.items():
            swatch=QPixmap(16,16)
            swatch.fill(Qt.transparent)
            painter=QPainter(swatch)
            painter.setBrush(QColor(board.view_color(key)))
            painter.setPen(QColor('#8696a5'))
            painter.drawRoundedRect(1,1,13,13,4,4)
            painter.end()
            control.setIcon(QIcon(swatch))
        for key,eye in self.eyes.items():
            present=key in available
            eye.setEnabled(present)
            self.solo[key].setEnabled(present)
            with QSignalBlocker(eye):eye.setChecked(key in board.shown)
            color=board.layer_color(key) if present else '#384752'
            self.swatches[key].setStyleSheet(f'background:{color};border-radius:3px')
        self.layer_count.setText(f'{len(board.shown)} / {len(available)}')
        board.update()

    def toggle_layer(self,key,on):
        shown=self.board.shown
        self.set_layers(shown|{key} if on else shown-{key})

    def set_layers(self,keys):
        self.board.shown=frozenset(keys)
        self.sync_layers()
        # A manual stack may differ from every preset.
        self.tabgroup.setExclusive(False)
        for key,tab in self.tabs.items():
            tab.setChecked(self.preset(key)==self.board.shown and tab.isEnabled())
        self.tabgroup.setExclusive(True)
        copper=self.board.shown & {'GTL','GBL'}
        if len(copper)==1:self.board.layer=next(iter(copper))
        elif not copper:self.board.layer='GBS' if self.board.shown & {'GBS','GBO'} else 'GTS'

    def preset(self,key):
        keys={'GKO','DRL'}
        if key:keys.add(key)
        if key in ('GTL','GBL'):keys.add(key[:2]+'O')
        return frozenset(keys & self.available_layers())

    def layer(self,key):
        self.inspector.hover=None
        self.board.layer=key
        self.tabs[key].setChecked(True)
        if self.board.mode=='text' and key:
            self.text_side.setCurrentIndex(int(key[1]=='B'))
        if self.board.mode not in ('inspect','assembly'):
            self.board.shown=self.preset(key)
            self.sync_layers()
        self.board.update()

    def toggle_route(self,on):
        if on and sum(map(len,self.project.groups().values()))>3000:
            self.route.setChecked(False)
            warn(self,'Маршрут доступен до 3000 точек')
            return
        self.board.show_route=on
        self.board.update()

    def select(self,ids):
        self.board.selected=ids
        self.selection()

    def tool_click(self,r,c):
        if c:
            self.select(self.rows[r][1].copy())

    def tool_change(self,item):
        if item.column()!=0:return
        ids=self.rows[item.row()][1]
        on=item.checkState()!=Qt.Unchecked
        self.edit(ids,lambda h:replace(h,enabled=on))

    def selection(self):
        ids=self.board.selected
        p=self.project
        group=[p.holes[i] for i in sorted(ids)]
        self.selected.setText('ВЫДЕЛЕНО   '+str(len(ids)))
        for w in [self.apply,self.sizebox,self.disable,self.restore,self.clear]:
            w.setEnabled(bool(ids))
        self.tools.clearSelection()
        for r,(_,members) in enumerate(self.rows):
            if members==ids:self.tools.selectRow(r)
        self.disable.setText('Исключить из сверловки' if all(h.enabled for h in group) else 'Включить в сверловку')
        if not ids:
            self.info.setText('Выберите отверстие, обведите группу рамкой или нажмите на диаметр слева.')
            self.sizebox.setValue(.01)
            self.sizebox.setSpecialValueText('—')
        else:
            sizes={h.diameter for h in group}
            self.sizebox.setSpecialValueText('')
            self.sizebox.setValue(min(sizes))
            if len(ids)>1:
                self.info.setText(f'Активно {sum(h.enabled for h in group)} из {len(group)}\nДиаметров {len(sizes)}   ·   Точек {sum(map(len,p.groups(ids).values()))}')
        self.inventory.setEnabled(bool(ids))
        self.inventory.setCurrentIndex(0)
        self.gcopy.setEnabled(len(ids)==1)
        if len(ids)==1:
            i=next(iter(ids))
            h=p.holes[i]
            x,y=p.local(h.center)
            self.info.setText(f'№ {i+1}   ·   {KINDS[h.kind]}   ·   Ø {h.original:g}\nПлата   X {h.center[0]:.5f}   Y {h.center[1]:.5f}\nОт нуля   X {x:.5f}   Y {y:.5f}')
            self.gcopy.setToolTip(p.g92(i)+' в мм. Только копирование, станок не подключён.')
        self.board.update()

    def refresh(self):
        p=self.project
        self.title()
        self.sync_layers()
        self.refresh_text()
        if self.board.mode=='assembly':self.assembly.refresh()
        self.reset_zero.setEnabled(p.origin is not None)
        self.inventory.clear()
        self.inventory.addItem('Сверло из набора…')
        for name,d,*_ in self.prefs.tools:
            self.inventory.addItem(f'Ø {d:g} мм   {name}')
        self.inventory.setVisible(bool(self.prefs.tools))
        n=sum(h.kind=='via' for h in p.holes)
        self.modes['via'].setText(f'Пайка Via  {len(p.soldered)}/{n}')
        self.modes['via'].setEnabled(n>0)
        self.toolbar.measure()
        self.undo.setEnabled(bool(self.previous))
        self.redo.setEnabled(bool(self.future))
        self.process.setText(f"Маршрут   {sum(p.done)}/{len(STEPS)-len(p.job['skipped'])}")
        l,b,r,t=p.bounds
        self.measure.setText(('Габариты ≈ ' if p.estimated else 'Плата  ')+f'{r-l:g} × {t-b:g} мм')
        if p.origin is not None:self.measure.setText(self.measure.text()+f'   ·   XY №{p.origin+1}')
        if r-l>p.stock[0]+1e-5 or t-b>p.stock[1]+1e-5:self.measure.setText(self.measure.text()+'   ·   За краем заготовки')
        self.rows=[]
        colors=palette(p.holes)
        with QSignalBlocker(self.tools):
            self.tools.setRowCount(len(colors))
            self.tools.setFixedHeight(min(9,len(colors))*34+4)
            for i,(d,color) in enumerate(colors.items()):
                ids={k for k,h in enumerate(p.holes) if h.diameter==d}
                self.rows.append((d,ids))
                n=sum(p.holes[k].enabled for k in ids)
                check=QTableWidgetItem()
                check.setFlags(Qt.ItemIsEnabled|Qt.ItemIsUserCheckable)
                check.setCheckState(Qt.Checked if n==len(ids) else Qt.PartiallyChecked if n else Qt.Unchecked)
                self.tools.setItem(i,0,check)
                num=QTableWidgetItem('●  '+(f'{d:.2f}' if round(d,2)==d else f'{d:g}'))
                num.setForeground(QColor(color))
                self.tools.setItem(i,1,num)
                count=QTableWidgetItem(str(n) if n==len(ids) else f'{n}/{len(ids)}')
                count.setTextAlignment(Qt.AlignCenter)
                self.tools.setItem(i,2,count)
        self.toolcount.setText(str(len(colors)))
        self.merge.setEnabled(merge_tools(p.holes)!=p.holes)
        for k,btn in self.kinds.items():
            count=sum(h.kind==k for h in p.holes)
            btn.setText(KINDS[k]+'    ·    '+str(count))
            btn.setEnabled(count>0)
        with QSignalBlocker(self.slider):
            self.slider.setValue(p.overlap)
        self.percent.setText(str(p.overlap)+' %')
        slots=[h for h in p.holes if h.enabled and h.end]
        self.slider.setEnabled(bool(slots))
        self.slots.setText(f'Пазов {len(slots)}   ·   Точек {sum(len(h.points(p.overlap)) for h in slots)}')
        groups=p.groups()
        total=sum(map(len,groups.values()))
        if total>3000:self.route.setChecked(False)
        self.summary.setText(f'{total} точек')
        self.counts.setText(f'Включено {sum(h.enabled for h in p.holes)} из {len(p.holes)}   ·   Свёрл {len(groups)}')
        self.export.setEnabled(bool(total))
        self.selection()

    def snapshot(self):
        p=self.project
        return p.holes,p.overlap,p.notes,p.done,p.origin,p.stock,p.soldered,p.job,p.name

    def set_state(self,state):
        p=self.project
        p.holes,p.overlap,p.notes,p.done,p.origin,p.stock,p.soldered,p.job,p.name=state

    def change(self,**changes):
        old=self.snapshot()
        for k,val in changes.items(): setattr(self.project,k,val)
        if old==self.snapshot():return
        try:self.project.validate()
        except ValueError as e:
            self.set_state(old)
            warn(self,e)
        else:
            self.previous=(self.previous+[old])[-100:]
            self.future.clear()
            self.track_changes()
        self.refresh()

    def track_changes(self):
        self.dirty=self.snapshot()!=self.saved_state
        if not self.project.token:return
        if self.dirty:self.autosave.start(3000)
        else:
            self.autosave.stop()
            try:storage.draft(self.project,True)
            except Exception as e:warn(self,e)

    def edit(self,ids,fn):
        self.change(holes=[fn(h) if i in ids else h for i,h in enumerate(self.project.holes)])

    def history(self,redo):
        src,dest=(self.future,self.previous) if redo else (self.previous,self.future)
        if src:
            dest.append(self.snapshot())
            old_marks=self.project.job['marks']
            self.set_state(src.pop())
            restored=self.project.job['marks']
            if restored!=old_marks:
                self.board.shown=self.board.shown|{'G'+m[0]+'O' for m in restored if m not in old_marks}
                self.mark_list.setCurrentIndex(0)
            self.track_changes()
            self.refresh()

    def toggle_selected(self):
        ids=self.board.selected
        on=not all(self.project.holes[i].enabled for i in ids)
        self.edit(ids,lambda h:replace(h,enabled=on))

    def all_enabled(self,on):
        self.edit(range(len(self.project.holes)),lambda h:replace(h,enabled=on))

    def resize_selected(self):
        self.edit(self.board.selected,lambda h:replace(h,diameter=self.sizebox.value()))

    def restore_selected(self):
        self.edit(self.board.selected,lambda h:replace(h,diameter=h.original))

    def merge_sizes(self):
        self.change(holes=merge_tools(self.project.holes))

    def change_overlap(self,value):
        self.change(overlap=value)

    def export_dialog(self):
        if self.export.isEnabled(): Export(self).exec_()

    def file_dialog(self):
        Files(self).exec_()

    def panel_dialog(self):
        from panel import Panel
        Panel(self).exec_()

    def fabrication(self,index=0):
        from fabrication import Fabrication
        Fabrication(self,index).exec_()

    def process_dialog(self):
        d=Process(self)
        if d.exec_():
            self.change(notes=d.notes.toPlainText(),done=d.checks,
                        job=dict(self.project.job,stages=d.stages,skipped=sorted(d.skipped)))
            if d.action is not None:
                if d.action==-1:self.export_dialog()
                elif d.action==-2:self.set_mode('via')
                elif d.action==-3:self.set_mode('inspect')
                elif d.action==-4:self.set_mode('assembly')
                elif d.action in (-5,-6):
                    from fabrication import Fabrication
                    dialog=Fabrication(self)
                    dialog.fields[0]['kind'].setCurrentIndex(1 if d.action==-5 else 2)
                    dialog.refresh()
                    dialog.exec_()
                else:self.fabrication(d.action)

    def new_project(self):
        name,_=QFileDialog.getOpenFileName(self,'Создать проект из экспорта EasyEDA',str(self.incoming.folder),'ZIP (*.zip *.ZIP)')
        if name and self.confirm() and self.load(name):self.save_as()

    def manage(self):
        self.close_calibration()
        self.close_3d()
        if not self.project:return
        if (self.dirty or not self.project.token) and not self.save():return
        from revisions import Manager
        try:Manager(self).exec_()
        except Exception as e:warn(self,e)

    def save_draft(self):
        if not self.project or not self.project.token or not self.dirty:return
        try:storage.draft(self.project)
        except Exception as e:self.hint.setText('Не удалось сохранить черновик — '+str(e))

    def save(self):
        return self.write(self.project.path) if self.project.path else self.save_as()

    def save_as(self):
        name,_=QFileDialog.getSaveFileName(self,'Сохранить проект',str(Path.home()/(self.project.name+'.pcbwork')),'PCB Workshop (*.pcbwork)')
        if not name:return False
        return self.write(name if name.endswith('.pcbwork') else name+'.pcbwork')

    def write(self,path):
        try:self.project.save(path)
        except Exception as e:
            warn(self,e)
            return False
        self.autosave.stop()
        self.incoming.reset()
        self.prefs.remember(path,self.project)
        self.dirty=False
        self.saved_state=self.snapshot()
        self.title()
        notify(self,'Проект сохранён   ·   '+Path(path).name)
        return True

    def confirm(self):
        if not self.dirty:return True
        result=QMessageBox.question(self,'PCB Workshop','Сохранить изменения проекта?',QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
        if result==QMessageBox.Discard:
            self.autosave.stop()
            if self.project.token:
                try:storage.draft(self.project,True)
                except Exception as e:warn(self,e)
            return True
        return result==QMessageBox.Save and self.save()

    def open_dialog(self):
        name,_=QFileDialog.getOpenFileName(self,'Открыть плату',str(Path.home()),FILTER)
        if name:self.open_input(name)

    def open_input(self,name):
        from revisions import identity,Manager
        p=self.project
        if p and p.token and p.identity and str(name).lower().endswith('.zip'):
            try:key=identity(Path(name))
            except Exception:key=()
            if p.identity==key:
                if self.dirty and not self.save():return
                try:Manager(self).update_zip(path=name)
                except Exception as e:warn(self,e)
                return
        if self.confirm():self.load(name)

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():e.acceptProposedAction()

    def dropEvent(self,e):
        self.open_input(e.mimeData().urls()[0].toLocalFile())

    def closeEvent(self,e):
        if not self.confirm():
            e.ignore()
            return
        for path in self.previews: Path(path).unlink(missing_ok=True)
        e.accept()


def application(stylesheet=ROOT/'style.qss'):
    app=QApplication(sys.argv)
    app.setStyle('Fusion')
    colors=app.palette()
    for role,hexcode in [(QPalette.Window,'#1a232d'),(QPalette.Button,'#263442'),
                         (QPalette.Base,'#121d26'),(QPalette.Text,'#e3ebf2'),
                         (QPalette.WindowText,'#e3ebf2'),(QPalette.ButtonText,'#e3ebf2'),
                         (QPalette.Highlight,'#337365'),(QPalette.HighlightedText,'#ffffff')]:
        colors.setColor(role,QColor(hexcode))
    app.setPalette(colors)
    app.setApplicationName('PCB Workshop')
    app.setFont(QFont('Inter',10))
    if stylesheet.exists():
        app.setStyleSheet(stylesheet.read_text())
    else:
        import zipfile
        with zipfile.ZipFile(sys.argv[0]) as z:app.setStyleSheet(z.read('style.qss').decode())
    app.hint_filter=NoHints(app)
    app.installEventFilter(app.hint_filter)
    return app


def run():
    app=application()
    if sys.argv[1:2]==['--machine']:
        from machine import machine_window
        win=machine_window(sys.argv[2:])
        if win is None:return 0
    else:
        win=Window(sys.argv[1] if len(sys.argv)>1 else None)
    win.showMaximized()
    return app.exec_()


if __name__=='__main__':
    sys.exit(run())
