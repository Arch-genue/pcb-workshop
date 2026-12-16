"""Interactive population guide. Positions are resolved by BoardView designators."""
from collections import defaultdict
import csv
from pathlib import Path
from PyQt5.QtCore import Qt,QPointF,QRectF,QSignalBlocker
from PyQt5.QtGui import QPen,QColor,QFont
from PyQt5.QtWidgets import (QLineEdit,QComboBox,QProgressBar,QHBoxLayout,QDialog,QVBoxLayout,
                             QPlainTextEdit,QFileDialog,QMessageBox,QCheckBox)
from boardview import pane,list_widget,entry
from connectivity import natural
from dialogs import label,button,warn
import bom


def row(layout,*widgets):
    line=QHBoxLayout()
    for w in widgets:line.addWidget(w)
    layout.addLayout(line)


class Assembly:
    def __init__(self,window):
        self.w=window
        self.board=window.board
        self.left,l=pane()
        self.right,r=pane()
        self.left.hide()
        self.right.hide()
        self.ref=''
        self.parts={}
        self.group=set()
        self.done=set()
        self.title=label('Монтаж','title')
        self.counter=label('','chip')
        row(l,self.title,self.counter)
        self.progress=QProgressBar()
        self.progress.setFormat('Установлено   %v / %m')
        l.addWidget(self.progress)
        self.search=QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('R1, 100nF, 0603, артикул…')
        l.addWidget(self.search)
        self.filter=QComboBox()
        self.filter.addItems(['Все позиции','Осталось установить','Установленные','Вне BOM / DNP','Проверить артикулы'])
        l.addWidget(self.filter)
        self.count=label('','caption')
        l.addWidget(self.count)
        self.groups=list_widget(self.choose_group)
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        l.addWidget(self.groups,1)
        self.source=label('','muted')
        self.source.setWordWrap(True)
        l.addWidget(self.source)
        row(l,button('Загрузить BOM…',self.import_table,'light'),button('Сброс',self.reset_table,'flat'))
        self.name=label('','numbers')
        self.value=label('','title')
        self.package=label('','description')
        self.summary=label('','chip')
        self.warning=label('','conflict')
        for widget in (self.name,self.value,self.package,self.summary,self.warning):
            widget.setWordWrap(True)
            widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
            r.addWidget(widget)
        self.more=button('Все свойства…',self.details,'flat')
        self.focus=button('Приблизить',self.zoom,'light')
        row(r,self.more,self.focus)
        self.caption=label('','caption')
        r.addWidget(self.caption)
        self.members=list_widget(lambda item:self.select(item.data(Qt.UserRole)))
        self.members.itemDoubleClicked.connect(lambda _:self.zoom())
        r.addWidget(self.members,1)
        self.follow=QCheckBox('Переходить к следующему')
        self.follow.setChecked(True)
        r.addWidget(self.follow)
        self.batch=button('Отметить группу',self.mark_group,'primary')
        self.batch.setToolTip('Shift+Пробел — отметить оставшиеся позиции группы на этой стороне')
        r.addWidget(self.batch)
        self.toggle=button('Установлено',self.mark,'light')
        r.addWidget(self.toggle)
        self.skip=button('Далее  →',self.next)
        row(r,button('Показать группу',lambda:self.zoom(True),'light'),self.skip)
        self.search.textChanged.connect(self.rebuild)
        self.search.returnPressed.connect(self.zoom)
        self.filter.currentIndexChanged.connect(self.rebuild)

    def load(self):
        self.ref=''
        self.last_source=None
        with QSignalBlocker(self.search):self.search.clear()
        with QSignalBlocker(self.filter):self.filter.setCurrentIndex(0)
        self.parts={}
        self.group=set()

    def side(self,ref):
        p=self.w.project
        layer=p.raw_parts.get(ref,{}).get('layer')
        if layer in (1,2):return 'T' if layer==1 else 'B'
        side=str(p.placement.get(ref,{}).get('LAYER','')).upper()
        if side in ('T','B'):return side
        return next((s for s in 'TB' if ref in self.w.inspector.boxes[s]),'')

    def refresh(self):
        p=self.w.project
        source=p.job['bom_override']
        if self.last_source is not source:
            self.parts=p.assembly_parts()
            self.last_source=source
            self.warnings=bom.conflicts(self.parts)
            self.keys={ref:(bom.group_key(ref,item),self.side(ref) or ref) for ref,item in self.parts.items()}
            self.ordered=sorted(self.parts,key=natural)
            self.active={ref for ref,i in self.parts.items() if not i['excluded']}
            self.lookup={ref:' '.join([ref]+[str(v) for k,v in item.items() if k!='extra']).casefold()
                         for ref,item in self.parts.items()}
        self.done=set(p.job['mounted']) & self.active
        self.progress.setRange(0,max(1,len(self.active)))
        self.progress.setValue(len(self.done))
        self.progress.setFormat(f'Установлено   {len(self.done)} / {len(self.active)}')
        self.counter.setText(f'№ {p.run:04}' if p.run else 'Черновик')
        self.counter.setToolTip('Отметки относятся к этому экземпляру' if p.run else 'При запуске производства монтаж начнётся с нуля')
        info='Импорт CSV' if source else 'BOM • EasyEDA' if p.bom_rows else 'По данным платы • без BOM.csv'
        if p.bom_error and not source:info='⚠ Не удалось прочитать BOM.csv'
        if self.warnings:info+=f'   ·   ⚠ {len(self.warnings)} арт.'
        self.source.setText(info)
        self.source.setToolTip(p.bom_error or 'При разных номиналах с одним артикулом проверьте данные в EasyEDA.')
        self.rebuild()

    def rebuild(self,*_):
        if self.board.mode!='assembly':return
        query=self.search.text().strip().casefold()
        f=self.filter.currentIndex()
        self.visible=defaultdict(list)
        self.all_groups=defaultdict(list)
        for ref in self.ordered:
            key=self.keys[ref]
            self.all_groups[key].append(ref)
            if query not in self.lookup[ref]:continue
            if f==1 and (ref not in self.active or ref in self.done):continue
            if f==2 and ref not in self.done:continue
            if f==3 and ref in self.active:continue
            if f==4 and self.parts[ref].get('mpn') not in self.warnings:continue
            self.visible[key].append(ref)
        self.groups.clear()
        self.rows={}
        for key,refs in self.visible.items():
            first=refs[0]
            item=self.parts[first]
            all_refs=self.all_groups[key]
            count=len(self.done.intersection(all_refs))
            status='DNP' if item['excluded'] else f'{count}/{len(all_refs)}'
            flag='⚠ ' if item.get('mpn') in self.warnings else ''
            subtitle=item.get('footprint') or ', '.join(refs[:4])
            if self.side(first):subtitle=('↑  ' if self.side(first)=='T' else '↓  ')+subtitle
            self.rows[key]=self.groups.count()
            entry(self.groups,f'{flag}{bom.title(item)}    ·    {status}\n{subtitle}',first)
            line=self.groups.item(self.groups.count()-1)
            line.setToolTip(', '.join(all_refs)+'\n'+subtitle)
            if count==len(all_refs):line.setForeground(QColor('#62e2bf'))
        self.count.setText(f'ГРУППЫ   {len(self.rows)}    /    ПОЗИЦИИ   {sum(map(len,self.visible.values()))}')
        candidates=[r for refs in self.visible.values() for r in refs]
        exact=next((ref for ref in candidates if query==ref.casefold()),None)
        chosen=exact or (self.ref if self.ref in candidates else None)
        if not chosen:chosen=next((r for r in candidates if r in self.active and r not in self.done),next(iter(candidates),''))
        self.select(chosen,switch=False)
        if chosen and (self.search.hasFocus() or self.filter.hasFocus()):
            side=self.side(chosen)
            if side and side!=self.w.inspector.side:self.w.layer('G'+side+'L')

    def choose_group(self,item):
        ref=item.data(Qt.UserRole)
        refs=self.visible[self.keys[ref]]
        self.select(next((r for r in refs if r not in self.done),ref))
        self.zoom(True)

    def select(self,ref,switch=True):
        if switch:self.board.setFocus()
        self.ref=ref
        self.group=set()
        self.board.cache_key=None
        self.board.update()
        for widget in (self.more,self.focus,self.toggle,self.skip):widget.setEnabled(bool(ref))
        self.batch.hide()
        if not ref:
            self.members.clear()
            self.name.setText('Нет позиций')
            for w in (self.value,self.package,self.warning,self.summary,self.caption):w.clear()
            return
        key=self.keys[ref]
        self.group=set(self.all_groups[key])
        self.groups.setCurrentRow(self.rows[key])
        part=self.parts[ref]
        side=self.side(ref)
        if switch and side and side!=self.w.inspector.side:self.w.layer('G'+side+'L')
        self.name.setText(ref)
        self.value.setText(bom.title(part))
        self.package.setText(' • '.join(x for x in (part.get('footprint'),part.get('manufacturer'),part.get('sku')) if x)
                             or 'Корпус не указан')
        raw=self.w.project.raw_parts.get(ref,{})
        angle=raw.get('rotation',self.w.project.placement.get(ref,{}).get('ANGLE'))
        where={'T':'Верх','B':'Низ','':'Сторона неизвестна'}[side]
        self.summary.setText(where+(f'   ·   {angle}°' if angle is not None else '')+
            ('   ·   Установлено' if ref in self.done else '   ·   DNP' if part['excluded'] else '   ·   Ожидает'))
        located=any(ref in boxes for boxes in self.w.inspector.boxes.values())
        self.focus.setEnabled(located)
        message=[]
        if not located:message.append('Нет координат площадок')
        if part.get('mpn') in self.warnings:message.append('Один артикул у разных номиналов')
        self.warning.setText('\n'.join(message))
        self.warning.setVisible(bool(message))
        self.caption.setText(f'В ГРУППЕ    {len(self.done & self.group)} / {len(self.group)}')
        refs=self.visible[key]
        pending=self.pending_group()
        if len(self.group)>1 and pending:
            self.batch.setText(f'Отметить группу   ·   {len(pending)} шт.')
            self.batch.setToolTip('Shift+Пробел  •  '+', '.join(sorted(pending,key=natural)))
            self.batch.show()
        while self.members.count()>len(refs):self.members.takeItem(self.members.count()-1)
        for index,r in enumerate(refs):
            icon='✓' if r in self.done else '–' if r not in self.active else '○'
            text=f'{icon}    {r}     {"↑" if self.side(r)=="T" else "↓" if self.side(r)=="B" else ""}'
            member=self.members.item(index)
            if member:
                member.setText(text)
                member.setData(Qt.UserRole,r)
            else:entry(self.members,text,r)
            if r==ref:self.members.setCurrentRow(index)
        self.toggle.setEnabled(ref in self.active)
        self.toggle.setText('Снять отметку' if ref in self.done else 'Пропустить • DNP' if part['excluded'] else 'Установлено   ·   Пробел')

    def pending_group(self):
        if not self.ref:return set()
        return (set(self.visible[self.keys[self.ref]]) & self.active) - self.done

    def mark_group(self):
        pending=self.pending_group()
        if not pending or len(self.group)<2:return
        self.apply_marks(pending,True)

    def next_ref(self,skip=()):
        refs=[r for group in self.visible.values() for r in group]
        pos=refs.index(self.ref)+1 if self.ref in refs else 0
        return next((r for r in refs[pos:]+refs[:pos] if r!=self.ref and r not in skip and r in self.active and r not in self.done),None)

    def next(self):
        ref=self.next_ref()
        if ref:self.select(ref)
        self.board.setFocus()

    def mark(self):
        if self.ref not in self.active:return
        self.apply_marks({self.ref},False)

    def apply_marks(self,refs,batch):
        side=self.side(self.ref)
        if side and side!=self.w.inspector.side:
            self.w.layer('G'+side+'L')
            self.board.setFocus()
            return
        advance=self.follow.isChecked() and (batch or self.ref not in self.done)
        target=self.next_ref(refs) if advance else None
        job=self.w.project.job
        mounted=set(job['mounted'])^refs
        self.w.change(job=dict(job,mounted=sorted(mounted,key=natural)))
        if target and self.keys[target] in self.visible:
            self.select(target)
            if batch:self.zoom(True)
            elif self.board.zoom>1.2:self.zoom()
        self.board.setFocus()

    def zoom(self,group=False):
        if not self.ref:return
        model=self.w.project.connectivity
        if not model:return
        side=self.side(self.ref)
        if side and side!=self.w.inspector.side:self.w.layer('G'+side+'L')
        self.w.inspector.focus([i for ref in (self.group if group else [self.ref]) for i in model.refs.get(ref,())])
        self.board.setFocus()

    def click(self,pos,zoom=False):
        index=self.w.inspector.point(pos) if self.w.project.connectivity else None
        if index is not None:ref=self.w.project.connectivity.pins[index].ref
        else:
            pt=QPointF(*self.board.world(pos))
            choices=[(box.width()*box.height(),r) for r,box in self.w.inspector.boxes[self.w.inspector.side].items()
                     if r in self.parts and box.contains(pt)]
            if not choices:return
            ref=min(choices)[1]
        if ref not in self.parts:return
        if ref not in self.visible.get(self.keys[ref],()):
            self.filter.setCurrentIndex(0)
            self.search.clear()
        self.select(ref,False)
        if zoom:self.zoom()

    def details(self):
        item=self.parts[self.ref]
        dialog=QDialog(self.w)
        dialog.setWindowTitle('Свойства • '+self.ref)
        dialog.resize(610,520)
        layout=QVBoxLayout(dialog)
        text=QPlainTextEdit()
        text.setReadOnly(True)
        properties={k:v for k,v in self.w.project.raw_parts.get(self.ref,{}).items() if k!='properties'}
        properties.update(item['extra'])
        properties.update({k:v for k,v in item.items() if k!='extra'})
        text.setPlainText('\n'.join(f'{k}    {v}' for k,v in properties.items() if v not in (None,'')))
        layout.addWidget(text)
        layout.addWidget(button('Закрыть',dialog.accept))
        dialog.exec_()

    def import_table(self):
        filename,_=QFileDialog.getOpenFileName(self.w,'Загрузить BOM из EasyEDA','','CSV (*.csv *.tsv *.txt)')
        if not filename:return
        try:
            path=Path(filename)
            if path.stat().st_size>8_000_000:raise ValueError('BOM больше 8 МБ')
            rows=bom.read_csv(path.read_bytes())
            known=set(self.w.project.raw_parts) or set(self.w.project.placement)
            extra=rows.keys()-known
            if extra:raise ValueError('Обозначения отсутствуют на плате — '+', '.join(sorted(extra)[:12]))
            if QMessageBox.question(self.w,'Замена BOM',f'Совпало {len(rows)} из {len(known)} позиций. Остальные сохранят свойства платы. Загрузить?',
                                    QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)==QMessageBox.Yes:
                self.w.change(job=dict(self.w.project.job,bom_override=rows))
        except (ValueError,OSError,csv.Error) as e:warn(self.w,e)

    def reset_table(self):
        self.w.change(job=dict(self.w.project.job,bom_override={}))

    def paint(self,p,tr):
        inspector=self.w.inspector
        side=inspector.side
        model=self.w.project.connectivity
        if not model:return
        p.save()
        p.setTransform(tr,True)
        p.setPen(Qt.NoPen)
        for i in model.sides[side]:
            pin=model.pins[i]
            ref=pin.ref
            if not self.board.visible.intersects(model.paths[i].boundingRect()):continue
            ink=('#71e9bd' if ref in self.done else '#ffc261' if ref==self.ref else
                 '#56cdfb' if ref in self.group else '#91a398' if ref in self.active else '#596971')
            p.fillPath(model.paths[i],QColor(ink))
            if ref==self.ref and pin.number=='1':
                p.setPen(QPen(QColor('#fffabe'),2/self.board.scale))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(model.paths[i].boundingRect().adjusted(-.13,-.13,.13,.13))
        for hole in self.w.project.initial:
            p.setPen(QPen(QColor('#101820'),hole.diameter,Qt.SolidLine,Qt.RoundCap))
            if hole.end:p.drawLine(QPointF(*hole.start),QPointF(*hole.end))
            else:p.drawPoint(QPointF(*hole.start))
        p.restore()
        p.save()
        p.setFont(QFont('Inter',9,QFont.Bold))
        for ref in sorted(self.group|self.done,key=lambda r:r==self.ref):
            box=inspector.boxes[side].get(ref)
            if not box:continue
            area=tr.mapRect(box).adjusted(-4,-4,4,4)
            if not area.intersects(self.board.viewport):continue
            color=QColor('#ffbf56' if ref==self.ref else '#77edb9' if ref in self.done else '#67cffa')
            p.setPen(QPen(color,2 if ref==self.ref else 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(area,3,3)
            if ref==self.ref or (area.width()>48 and area.height()>32):
                text=('✓ ' if ref in self.done else '')+ref
                tag=QRectF(area.left(),area.top()-19,p.fontMetrics().horizontalAdvance(text)+12,18)
                p.fillRect(tag,color)
                p.setPen(QColor('#101820'))
                p.drawText(tag,Qt.AlignCenter,text)
        p.restore()
