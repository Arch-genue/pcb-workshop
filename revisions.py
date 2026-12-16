"""Revision review, production lots and local EasyEDA exchange."""
import json
import zipfile
from pathlib import Path
from PyQt5.QtCore import Qt,QPointF,QRectF,QTimer,QFileSystemWatcher
from PyQt5.QtGui import QPainter,QColor,QImage,QPen
from PyQt5.QtWidgets import (QDialog,QHBoxLayout,QVBoxLayout,QListWidget,QComboBox,
    QLineEdit,QMessageBox,QFileDialog,QSlider,QSpinBox,QPlainTextEdit,QCheckBox)
from dialogs import label,button,warn,save_as
from project import Project,MAX_BYTES
from fabrication import Canvas
import storage
import comparison as diff
import cam


def row(layout,*widgets):
    bar=QHBoxLayout()
    for w in widgets:
        if w is None:bar.addStretch()
        else:bar.addWidget(w)
    layout.addLayout(bar)


def rect(p):
    l,b,r,t=p.bounds
    return QRectF(l,b,r-l,t-b)


class Diff(QDialog):
    def __init__(self,parent,old,new,importing=False):
        super().__init__(parent)
        self.p=old
        self.new=new
        self.setWindowTitle('PCB Diff   /   '+old.name)
        self.resize(1120,710)
        self.same=diff.signature(old)==diff.signature(new)
        self.geometry=[diff.layers(old),diff.layers(new)]
        self.issues=diff.transfer(old,new,self.geometry[1]) if importing and not self.same else []
        self.changes=list(diff.differences(old,new))
        self.target=None
        self.cache=None
        self.blink=False
        v=QVBoxLayout(self)
        self.mode=QComboBox()
        self.mode.addItems(['Наложение','Только изменения','Шторка','Мерцание','Рядом','Было','Стало'])
        self.mix=QSlider(Qt.Horizontal)
        self.mix.setRange(0,100)
        self.mix.setValue(50)
        self.mix.setFixedWidth(115)
        dest=new.source if importing else f'Ревизия {new.revision:02}'
        title=label(f'PCB Diff    /    {old.revision:02}   →   {dest}','title')
        title.setMaximumWidth(490)
        title.setToolTip(dest)
        row(v,title,None,self.mode,self.mix)
        body=QHBoxLayout()
        v.addLayout(body,1)
        controls=QVBoxLayout()
        body.addLayout(controls)
        self.layer=QComboBox()
        self.layer.setFixedWidth(292)
        first,second=diff.features(old),diff.features(new)
        self.keys=[k for k in diff.NAMES if k in first or k in second]
        changed=[k for k in self.keys if first.get(k)!=second.get(k)]
        for k in self.keys:self.layer.addItem(('●   ' if k in changed else '     ')+diff.NAMES[k],k)
        if changed:self.layer.setCurrentIndex(self.keys.index(changed[0]))
        controls.addWidget(label(f'Изменено слоёв   {len(changed)} / {len(self.keys)}','chip'))
        controls.addWidget(self.layer)
        controls.addWidget(label(f'ИЗМЕНЕНИЯ ОБЪЕКТОВ    {len(self.changes)}','caption'))
        self.list=QListWidget()
        self.list.setFixedWidth(292)
        for _,point,msg in self.changes:
            self.list.addItem(msg+('   (%.2f, %.2f)'%point if point else ''))
            self.list.item(self.list.count()-1).setToolTip(msg)
        self.list.currentRowChanged.connect(self.focus_change)
        controls.addWidget(self.list,1)
        if self.issues:
            controls.addWidget(label(f'ПРОВЕРЬТЕ ПЕРЕНОС   •   {len(self.issues)}','caption'))
            report=QPlainTextEdit()
            report.setReadOnly(True)
            report.setFixedWidth(292)
            report.setPlainText('\n\n'.join(self.issues))
            controls.addWidget(report,1)
        self.canvas=Canvas(self)
        self.canvas.bounds=rect(old).united(rect(new))
        self.canvas.mx,self.canvas.my=1,-1
        self.canvas.paint=self.render
        body.addWidget(self.canvas,1)
        self.xy=label('','mono')
        removed=label('●  Было','chip')
        removed.setStyleSheet('color:#ff737f')
        row(v,removed,label('●  Стало','chip'),label('Серый — совпадение','muted'),None,self.xy,
            button('Вписать',self.canvas.reset,'flat'))
        self.timer=QTimer(self)
        self.timer.setInterval(580)
        self.timer.timeout.connect(self.tick)
        self.mode.currentIndexChanged.connect(self.update_view)
        self.layer.currentIndexChanged.connect(self.update_view)
        self.mix.valueChanged.connect(self.update_view)
        self.comment=QLineEdit()
        self.comment.setPlaceholderText('Комментарий к ревизии')
        if importing:
            link=not old.identity and bool(new.identity)
            notes=[]
            if not old.identity or not new.identity:notes.append('Сверьте плату вручную. У одного из архивов нет UUID.')
            if link:notes.append('При подтверждении проект будет связан с UUID этого ZIP.')
            if self.same:notes.append('Производственные данные совпадают. Новая ревизия не нужна.')
            if not self.same:
                notes.append('Исходные файлы и экземпляры прежней ревизии сохранятся.')
                v.addWidget(self.comment)
            note=label(' '.join(notes),'description')
            note.setWordWrap(True)
            v.addWidget(note)
            ok=button('Связать с EasyEDA' if self.same else 'Принять ревизию',self.accept,'primary')
            ok.setEnabled(not self.same or link)
            if self.issues:
                agree=QCheckBox('Принимаю перечисленные изменения настроек')
                ok.setEnabled(False)
                agree.toggled.connect(ok.setEnabled)
                row(v,agree,None,button('Отмена',self.reject),ok)
            else:row(v,None,button('Закрыть',self.reject),ok)

    def place(self,pt):
        self.target=pt
        self.update_view()

    def focus_change(self,i):
        if i<0:return
        key,point,_=self.changes[i]
        self.layer.setCurrentIndex(self.keys.index(key))
        c=self.canvas
        c.reset()
        self.target=None
        if point is None:return
        c.zoom=min(70,max(3,c.bounds.width()/18))
        self.target=QPointF(*point)
        c.pan=QPointF(c.rect().center())-c.matrix().map(self.target)
        self.update_view()

    def tick(self):
        self.blink=not self.blink
        self.update_view()

    def update_view(self):
        mode=self.mode.currentIndex()
        if mode==3 and not self.timer.isActive():self.timer.start()
        if mode!=3:self.timer.stop()
        self.mix.setEnabled(mode in (0,2))
        self.canvas.image=None
        self.canvas.update()

    def render(self,q):
        c=self.canvas
        layer=self.layer.currentData()
        key=(layer,c.size(),q.transform())
        if key!=self.cache:
            self.images=[]
            for geometry,color in zip(self.geometry,('#ff6476','#46eac2')):
                image=QImage(c.size(),QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                brush=QPainter(image)
                brush.setTransform(q.transform())
                for path,w,fill,clear in geometry.get(layer,()):
                    brush.setCompositionMode(QPainter.CompositionMode_Clear if clear else QPainter.CompositionMode_SourceOver)
                    brush.setPen(QPen(QColor(color),w,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin) if w else Qt.NoPen)
                    brush.setBrush(QColor(color) if fill else Qt.NoBrush)
                    brush.drawPath(path)
                brush.end()
                self.images.append(image)
            self.cache=key
        a,b=self.images
        mode=self.mode.currentIndex()
        mix=self.mix.value()/100
        q.save()
        q.resetTransform()
        if mode in (0,1):
            if mode==0:
                common=a.copy()
                brush=QPainter(common)
                brush.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                brush.drawImage(0,0,b)
                brush.setCompositionMode(QPainter.CompositionMode_SourceIn)
                brush.fillRect(common.rect(),QColor('#718493'))
                brush.end()
                q.drawImage(0,0,common)
            for image,other,opacity in ((a,b,1-mix),(b,a,mix)):
                unique=image.copy()
                brush=QPainter(unique)
                brush.setCompositionMode(QPainter.CompositionMode_DestinationOut)
                brush.drawImage(0,0,other)
                brush.end()
                q.setOpacity(1 if mode else min(1,2*opacity))
                q.drawImage(0,0,unique)
        elif mode==2:
            x=round(c.width()*mix)
            q.setClipRect(0,0,x,c.height())
            q.drawImage(0,0,a)
            q.setClipRect(x,0,c.width()-x,c.height())
            q.drawImage(0,0,b)
            q.setClipping(False)
            q.setPen(Qt.white)
            q.drawLine(x,0,x,c.height())
        elif mode==4:
            q.scale(.5,.5)
            q.drawImage(0,c.height()//2,a)
            q.drawImage(c.width(),c.height()//2,b)
        else:q.drawImage(0,0,b if mode==6 or (mode==3 and self.blink) else a)
        q.restore()
        if self.target and mode!=4:
            radius=12/q.transform().m11()
            q.setPen(QPen(QColor('#ffca69'),0))
            q.setBrush(Qt.NoBrush)
            q.drawEllipse(self.target,radius,radius)


def candidate(p,path):
    other=Project(path,p.stock)
    if other.path:raise ValueError('Укажите экспорт EasyEDA, а не файл проекта')
    if p.identity and other.identity and p.identity!=other.identity:
        raise ValueError('Этот ZIP относится к другой плате или проекту EasyEDA.')
    if p.identity and not other.identity:
        raise ValueError('Для связанной платы требуется ZIP с UUID. Экспортируйте новым плагином.')
    return other


class Manager(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.window=window
        p=self.p=window.project
        self.setWindowTitle('Проект   /   '+p.name)
        self.resize(945,625)
        revisions,runs=storage.history(p)
        self.revisions=revisions
        self.runs=runs
        v=QVBoxLayout(self)
        row(v,label(p.name,'title'),label(f'Актуальная ревизия {p.current:02}','chip'),None,
            button('Обновить из ZIP…',self.update_zip,'light'))
        linked=label('EasyEDA   •   '+('   /   '.join(p.identity) if p.identity else 'Свяжите с платой через первый ZIP с UUID'),'muted')
        linked.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(linked)
        pending=window.incoming.pending
        if pending:
            v.addWidget(button('Новый экспорт   ·   '+pending.name+'   →   PCB Diff',lambda:self.update_zip(path=pending),'primary'))
        body=QHBoxLayout()
        v.addLayout(body,1)
        left,right=QVBoxLayout(),QVBoxLayout()
        body.addLayout(left,1)
        body.addLayout(right,1)
        left.addWidget(label('РЕВИЗИИ','caption'))
        self.versions=QListWidget()
        for i,(n,date,comment) in enumerate(revisions):
            self.versions.addItem(f'{"●" if n==p.current else "○"}  Rev. {n:02}    {date[:16].replace("T","   ")}\n     {comment or "Без комментария"}')
            if n==p.revision:self.versions.setCurrentRow(i)
        left.addWidget(self.versions)
        row(left,button('Открыть',self.open_revision),button('PCB Diff',self.compare),button('Исходник',self.extract))
        left.addWidget(button('Сделать актуальной',self.activate))
        right.addWidget(label('ИСТОРИЯ ПРОИЗВОДСТВА','caption'))
        self.units=QListWidget()
        for i,(n,rev,created,status,reason,updated) in enumerate(runs):
            self.units.addItem(f'№ {n:04}    •    Rev. {rev:02}    •    {status}\n{updated[:16].replace("T","   ")}   {reason[:35]}')
            self.units.item(i).setToolTip(reason)
            if n==p.run:self.units.setCurrentRow(i)
        if not runs:self.units.addItem('Ещё нет изготовленных плат')
        elif not p.run:self.units.setCurrentRow(0)
        right.addWidget(self.units)
        self.units.itemDoubleClicked.connect(lambda:self.open_run())
        self.versions.itemDoubleClicked.connect(lambda:self.open_revision())
        open_btn=button('Открыть экземпляр',self.open_run)
        open_btn.setEnabled(bool(runs))
        right.addWidget(open_btn)
        if p.run:
            self.status=QComboBox()
            self.status.addItems(storage.STATUS)
            self.status.setCurrentText(p.status)
            self.reason=QLineEdit(p.reason)
            self.reason.setPlaceholderText('Этап, результат или причина ошибки')
            row(v,label(f'№ {p.run:04}','chip'),self.status,self.reason,button('Записать результат',self.finish,'primary'))
        else:
            self.count=QSpinBox()
            self.count.setRange(1,100)
            row(v,label(f'Открыто   Rev. {p.revision:02}     /     Следующий № {p.next_number:04}','chip'),None,
                label('Количество'),self.count,button('В производство',self.start,'primary'))
        row(v,button('Папка обмена…',self.folder,'flat'),button('Журнал экспорта',self.log,'flat'),None,button('Закрыть',self.reject))

    def log(self):
        try:entries=storage.exports(self.p)
        except Exception as e:
            warn(self,e)
            return
        d=QDialog(self)
        d.setWindowTitle('Журнал экспорта')
        d.resize(740,420)
        layout=QVBoxLayout(d)
        layout.addWidget(label('Сверяйте ревизию и настройки перед использованием старых УП.','description'))
        history=QListWidget()
        layout.addWidget(history)
        if not entries:history.addItem('Экспортов пока нет')
        import hashlib
        current=hashlib.sha256(storage.dump(self.p.state()).encode()).hexdigest()
        for rev,unit,when,name,digest,setup in entries:
            tag=f'№ {unit:04}' if unit else 'Пробный'
            flag='   ·   Другая ревизия' if rev!=self.p.current else ''
            if rev==self.p.revision and unit==self.p.run and setup!=current:flag+='   ·   Проект изменён'
            history.addItem(f'{name}   /   R{rev:02}   /   {tag}{flag}\n{when.replace("T","   ")}')
            history.item(history.count()-1).setToolTip('SHA-256   '+digest)
        d.exec_()

    def folder(self):
        self.window.incoming.choose()
        self.reject()

    def selected(self):
        return self.revisions[self.versions.currentRow()][0]

    def reopen(self,revision=None,run=None):
        if self.window.load(self.p.path,revision,run):self.accept()

    def open_revision(self):
        self.reopen(self.selected())

    def open_run(self):
        if self.runs:self.reopen(run=self.runs[self.units.currentRow()][0])

    def compare(self):
        try:
            n=self.selected()
            if n==self.p.revision:raise ValueError('Выберите другую ревизию для сравнения с открытой.')
            Diff(self,self.p,Project(self.p.path,revision=n)).exec_()
        except Exception as e:warn(self,e)

    def extract(self):
        try:
            src=Project(self.p.path,revision=self.selected())
            save_as(self,src.source,src.data)
        except Exception as e:warn(self,e)

    def activate(self):
        try:
            n=self.selected()
            if n==self.p.current:return
            if QMessageBox.question(self,'Ревизии',f'Назначить ревизию {n:02} актуальной?')==QMessageBox.Yes:
                storage.activate(self.p,n)
                self.reopen()
        except Exception as e:warn(self,e)

    def update_zip(self,checked=False,path=None):
        if self.p.run or self.p.revision!=self.p.current:
            warn(self,'Откройте актуальную ревизию в списке слева для обновления.')
            return
        if not path:path=QFileDialog.getOpenFileName(self,'Обновить из EasyEDA',str(self.window.incoming.folder),'ZIP (*.zip *.ZIP)')[0]
        if not path:return
        try:
            other=candidate(self.p,path)
            view=Diff(self,self.p,other,True)
            if view.exec_():
                storage.accept(self.p,other,view.comment.text().strip())
                self.reopen()
        except Exception as e:warn(self,e)

    def start(self):
        count=self.count.value()
        first=self.p.next_number
        if QMessageBox.question(self,'Начать производство',
            f'Ревизия {self.p.revision:02}   ·   {count} шт. начиная с № {first:04}.\nЗакрепить номера и открыть первый экземпляр?',
            QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return
        try:self.reopen(run=storage.start(self.p,count))
        except Exception as e:warn(self,e)

    def finish(self):
        try:
            storage.result(self.p,self.status.currentText(),self.reason.text())
            self.reopen(run=self.p.run)
        except Exception as e:warn(self,e)


def identity(path):
    if path.stat().st_size>MAX_BYTES:return ()
    with zipfile.ZipFile(path) as archive:
        if 'manifest.json' not in archive.namelist():return ()
        info=archive.getinfo('manifest.json')
        if info.file_size>16384:return ()
        doc=json.loads(archive.read(info))
        if doc.get('format')=='pcb-workshop' and doc.get('version')==1:
            return doc.get('projectUuid'),doc.get('pcbUuid')
    return ()


class Incoming:
    def __init__(self,window):
        self.window=window
        self.pending=None
        default=Path.home()/'Downloads'
        self.folder=Path(window.prefs.db.value('incoming',str(default)))
        self.legacy={}
        self.watcher=QFileSystemWatcher(window)
        self.delay=QTimer(window)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.scan)
        self.timer=QTimer(window)
        self.timer.setInterval(15000)
        self.timer.timeout.connect(self.scan)
        self.watcher.directoryChanged.connect(lambda _:self.delay.start(900))
        self.reset()

    def choose(self):
        path=QFileDialog.getExistingDirectory(self.window,'Папка экспорта EasyEDA',str(self.folder))
        if path:
            self.folder=Path(path)
            self.window.prefs.db.setValue('incoming',path)
            self.reset()

    def reset(self):
        self.last=None
        self.pending=None
        self.timer.stop()
        self.delay.stop()
        if self.watcher.directories():self.watcher.removePaths(self.watcher.directories())
        p=self.window.project
        if p and p.token and p.identity:
            if self.folder.is_dir():self.watcher.addPath(str(self.folder))
            self.timer.start()
            self.delay.start(200)
        self.caption()

    def caption(self):
        p=self.window.project
        if not p:return
        target=self.window.manager_btn
        badge=f'R{p.revision:02}'+(f'  №{p.run:04}' if p.run else '')
        target.setText(('● Обновление  ' if self.pending else 'Проект  ')+badge)
        target.setToolTip(str(self.pending) if self.pending else 'Ревизии, PCB Diff и производство   Ctrl+R')

    def seen(self,p,incoming):
        # Pre-normalisation projects store raw command hashes. Recompute lazily
        # from their immutable archives without rewriting the user's database.
        with storage.database(p.path) as db:
            rows=db.execute('SELECT id,signature FROM revisions').fetchall()
        if any(saved==incoming for _,saved in rows):return True
        for revision,saved in rows:
            if saved.startswith(diff.SIGNATURE_VERSION):continue
            if saved not in self.legacy:
                source=p if p.revision==revision else Project(p.path,revision=revision)
                self.legacy[saved]=diff.signature(source)
            if self.legacy[saved]==incoming:return True
        return False

    def scan(self):
        p=self.window.project
        if not p or not p.identity or not p.token:return
        try:
            files=sorted(((f.stat().st_mtime_ns,f.stat().st_size,f) for f in self.folder.iterdir()
                         if f.suffix.lower()=='.zip' and f.is_file() and not f.is_symlink()),reverse=True)
        except OSError:files=[]
        if files==self.last:return
        self.last=files
        self.pending=None
        for _,_,path in files:
            try:
                if identity(path)!=p.identity:continue
                incoming=diff.signature(candidate(p,path))
                if not self.seen(p,incoming):self.pending=path
                break
            except Exception:
                continue
        self.caption()
