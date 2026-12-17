import os
import tempfile
from pathlib import Path
from PyQt5.QtCore import Qt, QUrl, QSignalBlocker
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QDialog,QFormLayout,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QLineEdit,
    QComboBox,QMessageBox,QFileDialog,QCheckBox,QPlainTextEdit,QListWidget,QAbstractItemView,QWidget)
from project import STEPS,OPTIONAL_STEPS,atomic_write,route,registration,gcode,excellon


def button(text,action,style=''):
    w=QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    w.setAutoDefault(False)
    w.clicked.connect(action)
    if style: w.setObjectName(style)
    return w


def label(text,style=''):
    w=QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    return w


def write_export(parent,project,filename,data):
    if project and project.path and Path(filename).resolve()==project.path.resolve():
        raise OSError('Выберите другой файл. Здесь хранится проект.')
    atomic_write(filename,data)
    from toolbar import notify
    from PyQt5.QtCore import QTimer
    from PyQt5.QtWidgets import QApplication
    top=parent
    while top and top.parentWidget():top=top.parentWidget()
    QTimer.singleShot(0,lambda:notify(QApplication.activeModalWidget() or top,'Экспорт завершён   ·   '+Path(filename).name))
    if project and project.token:
        import storage
        try:storage.log_export(project,filename,data)
        except Exception as e:warn(parent,f'Файл сохранён. Журнал экспорта недоступен — {e}')


def output_folder(parent):
    while parent and not hasattr(parent,'prefs'):parent=parent.parentWidget()
    if parent:
        folder=Path(parent.prefs.db.value('ui/output',str(Path.home())))
        if folder.is_dir():return folder
    return Path.home()


def save_as(parent,name,data):
    filename,_=QFileDialog.getSaveFileName(parent,'Сохранить файл',str(output_folder(parent)/Path(name).name))
    if filename:write_export(parent,getattr(parent,'p',None),filename,data)
    return bool(filename)


def snapshot_bytes(board,fmt):
    from PyQt5.QtCore import QBuffer,QIODevice,QMarginsF,QSizeF
    from PyQt5.QtGui import QPainter,QPdfWriter,QPageSize
    # Finish any zoom gesture so the capture uses the final, sharp frame.
    board.wheel_timer.stop()
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    if fmt=='PNG':
        image=board.grab().toImage()
        if image.isNull():raise ValueError('Не удалось получить снимок платы')
        image.setDevicePixelRatio(1)
        if not image.save(buf,'PNG'):raise ValueError('Не удалось записать PNG')
    elif fmt=='PDF':
        writer=QPdfWriter(buf)
        writer.setResolution(board.logicalDpiX())
        writer.setPageSize(QPageSize(QSizeF(board.size())*(72/writer.resolution()),QPageSize.Point,'PCB Workshop',QPageSize.ExactMatch))
        writer.setPageMargins(QMarginsF())
        painter=QPainter(writer)
        if not painter.isActive():raise ValueError('Не удалось создать PDF')
        try:board.paint_vector(painter)
        finally:painter.end()
        del writer
    else:raise ValueError('Неизвестный формат снимка')
    return bytes(buf.data())


def save_snapshot(window,fmt):
    data=snapshot_bytes(window.board,fmt)
    ext=fmt.lower()
    name=Path(window.project.output_name).name+'-вид.'+ext
    dialog=QFileDialog(window,'Сохранить вид платы',str(output_folder(window)/name),f'{fmt} (*.{ext})')
    dialog.setAcceptMode(QFileDialog.AcceptSave)
    dialog.setDefaultSuffix(ext)
    if dialog.exec_():
        write_export(window,window.project,dialog.selectedFiles()[0],data)
    dialog.deleteLater()


def warn(parent,error):
    QMessageBox.warning(parent,'PCB Workshop',str(error))


class Process(QDialog):
    tasks=[
        ('Сверьте масштаб и зеркальность. Подготовьте реперы до переноса.', [('Печать',0),('Реперы',2)]),
        ('Совместите обе стороны на просвет. После переноса осмотрите разрывы и перемычки.', [('Реперы',2)]),
        ('Проверьте узкие зазоры, остатки меди и целостность тонких дорожек.', [('BoardView',-3)]),
        ('Нанесите маску до основной сверловки. Выберите полярность. Проверьте открытие всех площадок и переходов под ручную пайку.', [('Маска • PDF',-5),('Лазер',1)]),
        ('Сверьте ноль и диаметры. Если фрезеруете пазы, исключите их из сверловки цепочкой.', [('Сверловка',-1),('Фрезеровка',3)]),
        ('Сравните центры отверстий с кольцами на обеих сторонах и проверьте посадку разъёмов.', [('BoardView',-3)]),
        ('Проверьте зазоры до площадок и расположение надписей на обеих сторонах.', [('Шелкография • PDF',-6),('Лазер',5)]),
        ('Запаяйте переходы с обеих сторон. Проверьте непрерывность каждого перехода.', [('Карта пайки',-2)]),
        ('Проверьте изоляцию питания от земли и прозвоните цепи по контактам.', [('BoardView',-3)]),
        ('Сверьте ориентацию компонентов и маркировку экземпляра.', [('Монтаж',-4),('BoardView',-3)])]

    def __init__(self,parent):
        super().__init__(parent)
        from PyQt5.QtWidgets import QProgressBar
        self.setWindowTitle('Маршрутная карта')
        self.resize(820,570)
        p=parent.project
        self.p=p
        self.stages=[list(row) for row in p.job['stages']]
        self.action=None
        v=QVBoxLayout(self)
        v.addWidget(label(p.name+'   /   Маршрутная карта','title'))
        self.progress=QProgressBar()
        self.skipped=set(p.job['skipped'])
        v.addWidget(self.progress)
        body=QHBoxLayout()
        v.addLayout(body,1)
        self.list=QListWidget()
        self.list.setMinimumWidth(276)
        self.checks=p.done.copy()
        self.list.addItems(STEPS)
        body.addWidget(self.list)
        detail=QVBoxLayout()
        body.addLayout(detail,2)
        self.title=label('','title')
        self.info=label('','chip')
        self.info.setWordWrap(True)
        self.tip=label('','description')
        self.tip.setWordWrap(True)
        for w in [self.title,self.info,self.tip]:detail.addWidget(w)
        buttons=QHBoxLayout()
        detail.addLayout(buttons)
        self.links=[]
        for n in range(2):
            w=button('',lambda _,k=n:self.jump(k),'light')
            buttons.addWidget(w)
            self.links.append(w)
        self.log=QPlainTextEdit()
        self.log.setPlaceholderText('Режимы, измерения, отклонения и исправления этого этапа…')
        detail.addWidget(self.log)
        self.toggle=button('',self.complete,'primary')
        actions=QHBoxLayout()
        self.skip=button('Пропустить',self.skip_stage,'light')
        actions.addWidget(self.skip)
        actions.addWidget(self.toggle,1)
        detail.addLayout(actions)
        self.notes=QPlainTextEdit()
        self.notes.setMaximumHeight(78)
        self.notes.setPlainText(p.notes)
        self.notes.setPlaceholderText('Общие заметки по партии…')
        v.addWidget(self.notes)
        v.addWidget(button('Применить',self.accept,'light'))
        self.log.textChanged.connect(self.record)
        self.list.currentRowChanged.connect(self.show_stage)
        self.list.setCurrentRow(self.next_pending(-1))

    def record(self):
        self.stages[self.list.currentRow()][0]=self.log.toPlainText()

    def jump(self,k):
        self.action=self.tasks[self.list.currentRow()][1][k][1]
        self.accept()

    def complete(self):
        from datetime import datetime
        i=self.list.currentRow()
        self.checks[i]=not self.checks[i]
        self.stages[i][1]=datetime.now().strftime('%d.%m.%Y %H:%M') if self.checks[i] else ''
        self.advance(i,self.checks[i])

    def next_pending(self,i):
        for offset in range(1,len(STEPS)+1):
            k=(i+offset)%len(STEPS)
            if not self.checks[k] and OPTIONAL_STEPS.get(k) not in self.skipped:return k
        return max(0,i)

    def advance(self,i,move):
        target=self.next_pending(i) if move else i
        if target!=i:self.list.setCurrentRow(target)
        else:self.show_stage(i)

    def skip_stage(self):
        i=self.list.currentRow()
        key=OPTIONAL_STEPS[i]
        self.skipped.symmetric_difference_update([key])
        self.advance(i,key in self.skipped)

    def show_stage(self,i):
        p=self.p
        for k,c in enumerate(self.checks):
            skip=OPTIONAL_STEPS.get(k) in self.skipped
            self.list.item(k).setText(('✓   ' if c else '—   ' if skip else f'{k+1:02}   ')+STEPS[k]+(' · пропуск' if skip else ''))
        self.progress.setMaximum(len(STEPS)-len(self.skipped))
        self.progress.setValue(sum(self.checks))
        self.progress.setFormat('Выполнено %v из %m   •   %p%')
        skipped=OPTIONAL_STEPS.get(i) in self.skipped
        self.skip.setVisible(i in OPTIONAL_STEPS and not self.checks[i])
        self.skip.setText('Вернуть в маршрут' if skipped else 'Пропустить этап')
        self.toggle.setVisible(not skipped)
        self.title.setText(STEPS[i]+('  ·  по желанию' if i in OPTIONAL_STEPS else ''))
        facts=['Заготовка %g × %g × 1,6 мм'%p.stock, f"Реперов  {len(p.job['refs'])}",
               f"Слоёв меди  {sum(k in p.layers for k in ('GTL','GBL'))}",
               f"Окон Via для проверки  {sum(h.kind=='via' for h in p.holes)}",
               f'Сверлений  {sum(map(len,p.groups().values()))}    /    Диаметров  {len(p.groups())}',
               'Ноль XY   %.3f, %.3f'%p.zero,
               f"Надписей   {len(p.job['marks'])}   •   Слоёв шелкографии   {sum(k in p.layers for k in ('GTO','GBO'))}",
               f"Переходы   {len(p.soldered)} / {sum(h.kind=='via' for h in p.holes)}",
               'BoardView доступен' if p.connectivity else 'Нет данных о цепях',
               f"Установлено   {len(p.job['mounted'])}   •   "+(f"№ {p.run:04}" if p.run else "Черновик")]
        self.info.setText(facts[i])
        tip,actions=self.tasks[i]
        self.tip.setText(tip)
        for n,w in enumerate(self.links):
            w.setVisible(n<len(actions))
            if n<len(actions):
                name,action=actions[n]
                w.setText(name)
                w.setEnabled((action!=-3 or bool(p.connectivity)) and (action!=-4 or self.parent().modes['assembly'].isEnabled()))
        with QSignalBlocker(self.log):self.log.setPlainText(self.stages[i][0])
        self.toggle.setText('Вернуть в работу   '+self.stages[i][1] if self.checks[i] else 'Завершить этап →')


class Files(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('Файлы из EasyEDA')
        self.resize(570,475)
        v=QVBoxLayout(self)
        v.addWidget(label('Исходные файлы проекта','title'))
        v.addWidget(label('Изменения сверловки сохраняются отдельно через «Экспорт».','muted'))
        self.p=parent.project
        self.files=parent.project.files
        self.list=QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.addItems(sorted(self.files))
        self.list.setCurrentRow(0)
        self.list.currentRowChanged.connect(self.refresh)
        self.list.itemDoubleClicked.connect(self.preview)
        v.addWidget(self.list)
        v.addWidget(label('Печать PDF в масштабе 100 % без подгонки.','muted'))
        row=QHBoxLayout()
        self.view=button('Открыть PDF',self.preview,'primary')
        row.addWidget(self.view)
        row.addWidget(button('Сохранить копию…',self.copy))
        v.addLayout(row)
        self.refresh()

    def refresh(self):
        self.view.setEnabled(self.list.currentItem().text().lower().endswith('.pdf'))

    def copy(self):
        name=self.list.currentItem().text()
        try:
            save_as(self,name,self.files[name])
        except OSError as e:
            warn(self,e)

    def preview(self):
        if not self.view.isEnabled(): return
        try:
            name=self.list.currentItem().text()
            with tempfile.NamedTemporaryFile(suffix='.pdf',delete=False) as f:
                f.write(self.files[name])
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(f.name)):
                os.unlink(f.name)
                raise OSError('Не удалось открыть PDF')
            self.parent().previews.append(f.name)
        except OSError as e:
            warn(self,e)


class Export(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.p=parent.project
        self.ids=parent.board.selected.copy()
        self.setWindowTitle('Экспорт сверловки')
        self.resize(640,475)
        v=QVBoxLayout(self)
        self.form=QFormLayout()
        v.addLayout(self.form)
        self.scope=QComboBox()
        self.scope.addItem('Все включённые')
        if self.ids: self.scope.addItem('Только выделенные и включённые')
        self.form.addRow('Объекты',self.scope)
        self.mode=QComboBox()
        self.mode.addItems(['Excellon  ·  цепочки сверлений','Excellon  ·  пазы G85','LinuxCNC  ·  один диаметр за запуск','GRBL 1.1  ·  шпиндель  ·  $32=0'])
        self.form.addRow('Формат',self.mode)
        self.tool=QComboBox()
        self.form.addRow('Сверло',self.tool)
        self.ref=QCheckBox('Привязать по двум выбранным отверстиям')
        self.refs=[i for i in sorted(self.ids) if not self.p.holes[i].end]
        if len(self.refs)!=2 or len(self.ids)!=2:
            self.ref.setText('Для привязки выделите ровно два круглых отверстия')
            self.ref.setEnabled(False)
        v.addWidget(self.ref)
        self.coords=[]
        self.refbox=QDialogRow()
        self.coord_fields=[]
        for i in self.refs[:2]:
            h=self.p.holes[i]
            self.refbox.row.addWidget(label(f'№{i+1}'))
            for axis in ['X','Y']:
                f=QLineEdit()
                f.setPlaceholderText(axis+' G54')
                self.coords.append(f)
                self.refbox.row.addWidget(f)
                self.coord_fields.append((f,axis,i))
        v.addWidget(self.refbox)
        self.reftext=label('    '.join(f'№{i+1}   X {self.p.holes[i].start[0]:.4f}   Y {self.p.holes[i].start[1]:.4f}' for i in self.refs[:2]),'muted')
        v.addWidget(self.reftext)
        self.params=QDialogRow()
        self.fields=[]
        for title in ['Z отвода, мм','Глубина, мм','мм/мин','об/мин','Разгон, с']:
            col=QVBoxLayout()
            col.addWidget(label(title,'muted'))
            f=QLineEdit()
            if title=='об/мин':
                self.speed_label=col.itemAt(0).widget()
            self.fields.append(f)
            col.addWidget(f)
            self.params.row.addLayout(col)
        v.addWidget(self.params)
        self.origin_text=label('','muted')
        v.addWidget(self.origin_text)
        self.warning=label('','muted')
        self.warning.setWordWrap(True)
        v.addWidget(self.warning)
        self.summary=label('','title')
        v.addWidget(self.summary)
        self.preview=QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setObjectName('code')
        v.addWidget(self.preview)
        self.savebtn=button('Сохранить…',self.save,'primary')
        from machine_link import launch
        self.machine=button('Открыть в «Станке»',lambda:launch(self,self.data,self.filename))
        actions=QHBoxLayout()
        actions.addWidget(self.machine)
        actions.addWidget(self.savebtn)
        v.addLayout(actions)
        self.mode.currentIndexChanged.connect(self.rebuild)
        self.scope.currentIndexChanged.connect(self.rebuild)
        self.tool.currentIndexChanged.connect(self.prefill)
        self.ref.toggled.connect(self.update_preview)
        for f in self.coords+self.fields: f.textChanged.connect(self.update_preview)
        self.rebuild()

    def rebuild(self):
        self.nc=self.mode.currentIndex()>=2
        self.speed_label.setText('Шпиндель S' if self.mode.currentIndex()==3 else 'об/мин')
        self.groups=self.p.groups(self.ids if self.scope.currentIndex() else None,self.mode.currentIndex()!=1)
        self.tool.blockSignals(True)
        self.tool.clear()
        if not self.nc: self.tool.addItem('Все диаметры',None)
        for d,items in self.groups.items():
            self.tool.addItem(f'Ø {d:g} мм    ·    {len(items)}',d)
        self.tool.blockSignals(False)
        self.params.setVisible(self.nc)
        self.ref.setVisible(self.nc)
        self.warning.setText('G54, Z0 на поверхности платы, коррекция длины отключена (G49). Глубина положительная. '
            'Программа запускает шпиндель M3. Проверьте ноль, зажимы, зазор и траекторию в симуляции. '
            'Для перекрывающихся отверстий проверьте пригодность инструмента.' if self.nc else
            'Вид сверху, абсолютные координаты, миллиметры.')
        self.prefill()

    def prefill(self):
        if self.nc:
            data=next((t for t in self.parent().prefs.tools if t[1]==self.tool.currentData()),None)
            for i in [2,3]:
                with QSignalBlocker(self.fields[i]):
                    self.fields[i].setText(str(data[i]) if data and (i!=3 or self.mode.currentIndex()!=3) else '')
        self.update_preview()

    def update_preview(self):
        self.refbox.setVisible(self.nc and self.ref.isChecked())
        self.reftext.setVisible(self.nc and self.ref.isChecked())
        for field,axis,i in self.coord_fields:
            field.setPlaceholderText(axis+' G54')
            field.setToolTip(f'Координата {axis} центра №{i+1} в G54, мм')
        self.savebtn.setEnabled(False)
        self.machine.setVisible(self.mode.currentIndex()==3)
        self.machine.setEnabled(False)
        self.preview.clear()
        d=self.tool.currentData()
        groups={d:self.groups[d]} if d else self.groups
        aligned=self.nc and self.ref.isChecked()
        self.origin_text.setText('Привязка по двум центрам в G54 заменяет ноль проекта.' if aligned else
             'Начало XY на плате   %.6f, %.6f мм. G92 в файл не вставляется.'%self.p.zero)
        if not aligned and self.p.origin is not None:
            groups={size:[(self.p.local(a),self.p.local(b) if b else None) for a,b in items] for size,items in groups.items()}
        try:
            if not groups: raise ValueError('Нет активных отверстий')
            self.summary.setText(f'Операций  {sum(map(len,groups.values()))}     /     Свёрл  {len(groups)}')
            if self.nc:
                fields=self.fields+(self.coords if self.ref.isChecked() else [])
                if not all(f.text().strip() for f in fields):
                    self.preview.setPlainText('Заполните параметры для предварительного просмотра.')
                    return
                values=[float(f.text().replace(',','.')) for f in fields]
                if len(groups[d])>3000: raise ValueError('Разбейте задание на группы до 3000 точек')
                pts=route(groups[d])
                if self.ref.isChecked():
                    a,b=[self.p.holes[i].start for i in self.refs]
                    fn=registration(a,b,values[5:7],values[7:9])
                    pts=list(map(fn,pts))
                if self.mode.currentIndex()==3:
                    from cam import spindle
                    safe,depth,feed,speed,delay=values[:5]
                    self.data=spindle([[pt] for pt in pts],safe,depth,depth,feed,feed,speed,delay)
                    self.filename=f'{self.p.output_name}-D{d:g}.nc'
                else:
                    self.data=gcode(pts,d,*values[:5])
                    self.filename=f'{self.p.output_name}-D{d:g}.ngc'
            else:
                self.data=excellon(groups)
                self.filename=self.p.output_name+('-G85' if self.mode.currentIndex() else '-chain')+(f'-D{d:g}' if d else '')+'.drl'
            self.preview.setPlainText(self.data.decode('ascii'))
            self.savebtn.setEnabled(True)
            self.machine.setEnabled(self.mode.currentIndex()==3)
        except (ValueError,OverflowError) as e:
            self.summary.setText('Проверьте параметры')
            self.preview.setPlainText(str(e))

    def save(self):
        try:
            if save_as(self,self.filename,self.data):
                self.accept()
        except OSError as e:
            warn(self,e)


class QDialogRow(QWidget):
    def __init__(self):
        super().__init__()
        self.row=QHBoxLayout(self)
        self.row.setContentsMargins(0,0,0,0)


class DxfDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('Экспорт DXF')
        self.p=parent.project
        layout=QVBoxLayout(self)
        layout.addWidget(label('Чертёж 1:1  ·  миллиметры','title'))
        layout.addWidget(label('Контур GKO включён.' if self.p.layers.get('GKO') else 'Нет контура GKO. Экспортируются только выбранные слои.'))
        self.drills=QCheckBox('Включённые отверстия и пазы')
        self.drills.setChecked(True)
        self.blank=QCheckBox('Заготовка по центру платы')
        layout.addWidget(self.drills)
        layout.addWidget(self.blank)
        layout.addWidget(label('Вид сверху. Начало XY на плате  %.5f, %.5f'%self.p.zero,'muted'))
        layout.addWidget(button('Сохранить DXF…',self.write,'primary'))

    def write(self):
        from drawing import dxf
        try:
            if save_as(self,self.p.output_name+'.dxf',dxf(self.p,self.drills.isChecked(),self.blank.isChecked())):
                self.accept()
        except (ValueError,OSError,TypeError) as e:
            warn(self,e)
