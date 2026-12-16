"""Read-only board inspection panels and on-canvas annotations."""
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QPen, QColor, QFont
from PyQt5.QtWidgets import (QFrame,QVBoxLayout,QHBoxLayout,QListWidget,QListWidgetItem,
                             QLineEdit,QCheckBox,QApplication,QAbstractItemView)
from dialogs import label,button
from connectivity import natural


def pane():
    widget=QFrame()
    widget.setObjectName('side')
    layout=QVBoxLayout(widget)
    layout.setContentsMargins(14,15,14,14)
    layout.setSpacing(10)
    return widget,layout


def list_widget(activate):
    widget=QListWidget()
    widget.setObjectName('inspect')
    widget.setUniformItemSizes(True)
    widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    widget.itemClicked.connect(activate)
    widget.itemActivated.connect(activate)
    return widget


def entry(widget,text,key):
    item=QListWidgetItem(text)
    item.setToolTip(text)
    item.setData(Qt.UserRole,key)
    widget.addItem(item)


class Inspector:
    def __init__(self,window):
        self.window=window
        self.board=window.board
        self.model=None
        self.active=None
        self.ref=self.net=''
        self.hover=None
        self.left,l=pane()
        self.right,r=pane()
        l.addWidget(label('BoardView','title'))
        self.totals=label('','muted')
        l.addWidget(self.totals)
        self.search=QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText('U2, USB1.A6, GND…')
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.first)
        l.addWidget(self.search)
        switches=QHBoxLayout()
        self.ref_button=button('Компоненты',lambda:self.switch(False),'tab')
        self.net_button=button('Цепи',lambda:self.switch(True),'tab')
        for b in (self.ref_button,self.net_button):
            b.setCheckable(True)
            switches.addWidget(b)
        l.addLayout(switches)
        self.results=list_widget(self.activate)
        l.addWidget(self.results)
        self.labels=QCheckBox('Обозначения')
        self.labels.setChecked(True)
        self.labels.toggled.connect(self.board.update)
        l.addWidget(self.labels)
        self.traces=QCheckBox('Подсветка меди')
        self.traces.setChecked(True)
        self.traces.toggled.connect(self.board.update)
        l.addWidget(self.traces)
        self.caption=label('КОНТАКТ','caption')
        r.addWidget(self.caption)
        self.title=label('','title')
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r.addWidget(self.title)
        self.description=label('','description')
        self.description.setWordWrap(True)
        r.addWidget(self.description)
        self.net_label=label('','chip')
        self.net_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.net_label.setWordWrap(True)
        r.addWidget(self.net_label)
        self.conflict=label('','conflict')
        self.conflict.setWordWrap(True)
        r.addWidget(self.conflict)
        controls=QHBoxLayout()
        self.fit=button('Вся цепь',self.fit_net)
        self.copy=button('Копировать',self.copy_text)
        controls.addWidget(self.fit)
        controls.addWidget(self.copy)
        r.addLayout(controls)
        self.links_title=label('','caption')
        r.addWidget(self.links_title)
        self.links=list_widget(self.jump)
        r.addWidget(self.links,1)
        self.pins_title=label('','caption')
        r.addWidget(self.pins_title)
        self.pins=list_widget(self.jump)
        r.addWidget(self.pins,1)
        r.addWidget(button('Снять выделение',self.clear,'flat'))
        self.left.hide()
        self.right.hide()

    def load(self,model):
        self.model=model
        self.hover=None
        self.boxes={'T':{},'B':{}}
        self.results.clear()
        self.search.clear()
        if not model:return
        for side in self.boxes:
            for i in model.sides[side]:
                pin=model.pins[i]
                box=model.paths[i].boundingRect()
                previous=self.boxes[side].get(pin.ref,QRectF())
                self.boxes[side][pin.ref]=previous.united(box)
        self.traces.setEnabled(bool(model.copper))
        self.traces.setToolTip('Геометрия Gerber без неоднозначных участков' if model.copper else
                               'Для этого Gerber доступна только подсветка контактов')
        self.totals.setText(f'{len(model.refs)} поз.    {len(model.pins)} конт.    {len(model.nets)} цеп.')
        self.switch(False)
        self.clear()

    def clear(self):
        self.results.clearSelection()
        self.pick()

    def switch(self,nets):
        self.net_button.setChecked(nets)
        self.ref_button.setChecked(not nets)
        self.filter()

    def filter(self):
        self.results.clear()
        if not self.model:return
        query=self.search.text().strip().casefold()
        items=[]
        def include(name,kind,key,count=''):
            s=name.casefold()
            if query not in s:return
            priority=0 if s==query else 1 if s.startswith(query) else 2
            items.append((priority,natural(name),kind,key,name,count))
        if query or self.ref_button.isChecked():
            for name,ids in self.model.refs.items():
                include(name,'ref',name,f'{len(ids)} конт.')
        if query or self.net_button.isChecked():
            for name,ids in self.model.nets.items():
                include(name,'net',name,f'{len(ids)} точ.')
        if query:
            for i,pin in enumerate(self.model.pins):
                include(pin.name,'pin',i,pin.net)
        for _,_,kind,key,name,count in sorted(items):
            entry(self.results,f'{name}    {count}',(kind,key))
        if items and query:self.results.setCurrentRow(0)

    def first(self):
        item=self.results.currentItem()
        if item:self.activate(item)

    def activate(self,item):
        kind,key=item.data(Qt.UserRole)
        if kind=='pin':
            self.focus_pin(key)
        elif kind=='net':
            self.pick(net=key)
            self.fit_net()
        else:
            self.pick(ref=key)
            self.focus(self.model.refs[key])

    def jump(self,item):
        self.focus_pin(item.data(Qt.UserRole))

    def focus_pin(self,i):
        self.pick(i)
        self.focus([i])

    def focus(self,indices):
        if not indices:return
        board=self.board
        if not any(self.side in self.model.pins[i].side for i in indices):
            self.window.layer('GTL' if self.side=='B' else 'GBL')
        box=QRectF()
        for i in indices:
            box=box.united(self.model.paths[i].boundingRect())
        w,h=board.width(),board.height()
        board.zoom=1
        board.matrix()
        target=min((w-85)/max(10,box.width()+4),(h-85)/max(8,box.height()+4))
        board.zoom=max(.35,min(150,target/board.scale))
        board.pan=QPointF()
        board.pan=QPointF(w/2,h/2)-board.matrix().map(box.center())
        board.zoomed.emit(round(board.zoom*100))
        board.update()

    def fit_net(self):
        self.focus(self.model.nets.get(self.net,[]))

    @property
    def side(self):
        return 'B' if self.board.layer in ('GBL','GBS') else 'T'

    def point(self,pos):
        return self.model.pin_at(self.side,self.board.world(pos),min(.18,3/self.board.scale))

    def click(self,pos,zoom=False):
        i=self.point(pos)
        if i is not None:
            self.pick(i)
            if zoom:self.focus([i])
            return
        net=self.model.net_at(self.side,self.board.world(pos))
        if net:
            self.pick(net=net)
            if zoom:self.fit_net()
            return
        x,y=self.board.world(pos)
        hits=[(box.width()*box.height(),ref) for ref,box in self.boxes[self.side].items()
              if box.contains(QPointF(x,y))]
        if hits:
            ref=min(hits)[1]
            self.pick(ref=ref)
            if zoom:self.focus(self.model.refs[ref])
        else:self.clear()

    def copy_text(self):
        from toolbar import notify
        notify(self.window,'Данные контакта скопированы')
        info=[self.title.text(),self.net,self.description.text()]
        QApplication.clipboard().setText('\n'.join(filter(None,info)))

    def pick(self,i=None,net='',ref=''):
        self.active=i
        self.hover=None
        self.pins.clear()
        self.links.clear()
        if i is not None:
            pin=self.model.pins[i]
            ref,net=pin.ref,pin.net
            side={'T':'Верх','B':'Низ','TB':'Сквозной'}[pin.side]
            x,y=self.board.project.local((pin.x,pin.y))
            self.caption.setText('КОНТАКТ')
            self.title.setText(pin.name)
            self.description.setText(f'{side}   ·   {pin.width:.2f} × {pin.height:.2f} мм\nX {x:.4f}    Y {y:.4f} мм')
        elif ref:
            self.caption.setText('КОМПОНЕНТ')
            self.title.setText(ref)
            self.description.setText('Выберите вывод на плате или в списке.')
        elif net:
            self.caption.setText('ЦЕПЬ')
            self.title.setText('Точки подключения')
            self.description.setText('Щёлкните по контакту для перехода.')
        else:
            self.caption.setText('ПРОСМОТР ПЛАТЫ')
            self.title.setText('Выберите контакт')
            self.description.setText('Нажмите на площадку или дорожку. Двойной щелчок приблизит выбранную точку.\n\nCtrl+F — поиск компонента, контакта или цепи.')
        self.ref,self.net=ref,net
        # Keep the navigator in sync even for selections made directly on the PCB.
        if not self.search.text():
            target=('net',net) if self.net_button.isChecked() else ('ref',ref)
            self.results.clearSelection()
            for row in range(self.results.count()):
                item=self.results.item(row)
                if item.data(Qt.UserRole)==target:
                    self.results.setCurrentItem(item)
                    self.results.scrollToItem(item)
                    break
        others=self.model.conflicts.get(net,set())
        self.conflict.setVisible(bool(others))
        self.conflict.setText('Общая медь с '+', '.join(sorted(others))+'. Проверьте цепи в EasyEDA.')
        self.fit.setEnabled(bool(net))
        self.copy.setEnabled(bool(net or ref))
        self.net_label.setVisible(bool(net or i is not None))
        self.net_label.setText(net or 'Без цепи')
        links=self.model.nets.get(net,[])
        pins=self.model.refs.get(ref,[])
        self.links_title.setText(f'КОНТАКТЫ ЦЕПИ    {len(links)}')
        self.pins_title.setText(f'ВЫВОДЫ {ref}    {len(pins)}')
        for widget in (self.links,self.links_title): widget.setVisible(bool(links))
        for widget in (self.pins,self.pins_title): widget.setVisible(bool(pins))
        for widget,ids in [(self.links,links),(self.pins,pins)]:
            for j in ids:
                pin=self.model.pins[j]
                side={'T':'верх','B':'низ','TB':'сквозной'}[pin.side]
                text=f'{pin.name}     {side}' if widget==self.links else f'{pin.number}     {pin.net or "—"}'
                entry(widget,text,j)
            if i in ids:
                widget.setCurrentRow(ids.index(i))
                widget.scrollToItem(widget.currentItem())
        self.board.update()

    def paint(self,p,tr):
        model=self.model
        side=self.side
        panel=self.board
        p.save()
        p.setTransform(tr,True)
        scale=panel.scale
        p.setPen(Qt.NoPen)
        if self.net and self.traces.isChecked():
            p.setBrush(QColor('#2dccab'))
            for path in model.copper.get(side,{}).get(self.net,[]):
                if panel.visible.intersects(path.boundingRect()):p.drawPath(path)
        # Render the drill openings independently from the editable drilling job.
        for i in model.sides[side]:
            pin=model.pins[i]
            if not panel.visible.intersects(model.paths[i].boundingRect()):continue
            selected=i==self.active
            color=('#fff5b0' if selected else '#66ffdd' if self.net and pin.net==self.net
                   else '#f7be66' if pin.ref==self.ref else '#77938b' if self.net or self.ref else '#deba79')
            p.setBrush(QColor(color))
            p.setPen(Qt.NoPen)
            p.drawPath(model.paths[i])
        for h in panel.project.initial:
            if not h.end and not panel.visible.adjusted(-h.diameter,-h.diameter,h.diameter,h.diameter).contains(*h.start):continue
            p.setPen(QPen(QColor('#0c171c'),h.diameter,Qt.SolidLine,Qt.RoundCap))
            if h.end:p.drawLine(QPointF(*h.start),QPointF(*h.end))
            else:p.drawPoint(QPointF(*h.start))
        p.restore()
        p.save()
        p.setFont(QFont('Inter',9,QFont.DemiBold))
        labels=[]
        for ref,box in sorted(self.boxes[side].items(),key=lambda item:item[0]!=self.ref):
            rect=tr.mapRect(box).adjusted(-3,-3,3,3)
            if not rect.intersects(panel.viewport):continue
            highlight=ref==self.ref
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#ffca70') if highlight else QColor(156,198,193,95),1.6 if highlight else 1))
            p.drawRoundedRect(rect,3,3)
            if not self.labels.isChecked() and not highlight:continue
            width=p.fontMetrics().horizontalAdvance(ref)+9
            tag=QRectF(rect.center().x()-width/2,rect.top()-17,width,16)
            if not highlight and (scale<16 and width>rect.width()+13 or any(t.intersects(tag) for t in labels)):
                continue
            labels.append(tag)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#ffca70') if highlight else QColor(13,36,37,220))
            p.drawRoundedRect(tag,3,3)
            p.setPen(QColor('#162127') if highlight else QColor('#c3ded9'))
            p.drawText(tag,Qt.AlignCenter,ref)
        if self.labels.isChecked() and scale>=19:
            # Text stays upright under a horizontal mirror. Only draw labels
            # that fit inside the actual pad and leave clearance to its edge.
            font=QFont('Inter')
            font.setBold(True)
            for i in model.sides[side]:
                pin=model.pins[i]
                if pin.side=='TB':continue
                area=tr.mapRect(model.paths[i].boundingRect())
                if not area.intersects(panel.viewport):continue
                height=min(14,int(min(area.width(),area.height())-3))
                if height<9:continue
                font.setPixelSize(height)
                p.setFont(font)
                if p.fontMetrics().horizontalAdvance(pin.number)+5>max(area.width(),area.height()):continue
                p.save()
                p.translate(area.center())
                if area.width()<area.height():p.rotate(-90)
                p.setPen(QColor('#0d2526'))
                p.drawText(QRectF(-60,-12,120,24),Qt.AlignCenter,pin.number)
                p.restore()
            p.setFont(QFont('Inter',9,QFont.DemiBold))
        if self.active is not None and side in model.pins[self.active].side:
            rect=tr.mapRect(model.paths[self.active].boundingRect()).adjusted(-4,-4,4,4)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor('#fff2a1'),2))
            p.drawRoundedRect(rect,4,4)
        p.restore()

    def paint_hover(self,p,tr):
        if self.hover is None:return
        p.save()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#ffffff'),1.8))
        p.drawPath(tr.map(self.model.paths[self.hover]))
        p.restore()
