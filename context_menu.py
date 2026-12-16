"""Commands on the board use the same project history as the inspector panels."""
from PyQt5.QtCore import Qt,QPointF
from PyQt5.QtWidgets import QMenu,QApplication,QInputDialog
from toolbar import icon,notify
from dialogs import warn
import cam


def board_menu(w,pos):
    b,p=w.board,w.project
    menu=QMenu(w)
    menu.setAttribute(Qt.WA_DeleteOnClose)
    def action(image,text,fn):
        menu.addAction(icon(image),text,fn)
    def copy(text):
        QApplication.clipboard().setText(text)
        notify(w,'Скопировано   ·   '+text)
    i=b.hit(pos)
    index=w.inspector.point(pos) if p.connectivity and b.layer in ('GTL','GBL') else None
    pin=p.connectivity.pins[index] if index is not None else None
    point=b.world(pos)
    if i is not None:
        h=p.holes[i]
        point=h.center
        def select():
            w.set_mode('')
            w.select({i})
        def diameter():
            size,ok=QInputDialog.getDouble(w,'Диаметр сверла',f'Отверстие №{i+1}, мм',h.diameter,.01,100,5)
            if ok:
                select()
                w.sizebox.setValue(size)
                w.resize_selected()
        def reference():
            refs=[r for r in p.job['refs'] if r[2]!=i]
            if len(refs)==len(p.job['refs']):
                refs.append([*point,i])
                from copy import copy as clone
                candidate=clone(p)
                candidate.job=dict(p.job,refs=refs)
                try:
                    blocked=list(cam.keepouts(p,b.layers,p.job['drill'],p.job['clearance'])) if any(r[2] is None for r in refs) else None
                    cam.check_refs(candidate,blocked)
                except ValueError as exc:
                    warn(w,str(exc)+' Проверьте диаметр сверла в разделе «Реперные отверстия».')
                    return
            w.change(job=dict(p.job,refs=refs))
            notify(w,f'Реперов на плате   ·   {len(refs)}')
        def toggle():
            select()
            w.toggle_selected()
        def similar():
            w.set_mode('')
            w.select({k for k,item in enumerate(p.holes) if item.diameter==h.diameter})
        menu.addAction(f'№ {i+1}     Ø {h.diameter:g} мм').setEnabled(False)
        action('crosshair','Назначить нулём XY',lambda:w.set_zero(i))
        if not h.end:
            exists=any(r[2]==i for r in p.job['refs'])
            action('record-circle','Снять репер' if exists else 'Назначить репером',reference)
        action('sliders','Изменить диаметр…',diameter)
        action('dash-square','Исключить из сверловки' if h.enabled else 'Включить в сверловку',toggle)
        action('check2-square','Выделить этот диаметр',similar)
        action('copy','Копировать G92',lambda:copy(p.g92(i)))
        menu.addSeparator()
    ref=pin.ref if pin else ''
    net=pin.net if pin else ''
    if not pin and p.connectivity and b.layer in ('GTL','GBL'):
        side=w.inspector.side
        net=p.connectivity.net_at(side,point)
        hits=[(box.width()*box.height(),name) for name,box in w.inspector.boxes[side].items()
              if box.contains(QPointF(*point))]
        if hits:ref=min(hits)[1]
    if pin and i is None:point=(pin.x,pin.y)
    if ref or net:
        def inspect():
            w.set_mode('inspect')
            if pin:w.inspector.pick(index)
            elif ref:w.inspector.pick(ref=ref)
            else:w.inspector.pick(net=net)
        def assemble():
            w.set_mode('assembly')
            w.assembly.search.clear()
            w.assembly.filter.setCurrentIndex(0)
            if ref in w.assembly.parts:w.assembly.select(ref)
        action('cpu','BoardView   ·   '+(pin.name if pin else ref or net),inspect)
        if ref in p.raw_parts or ref in p.placement or ref in p.bom_rows:
            action('motherboard',f'Монтаж   ·   {ref}',assemble)
        if net:action('copy','Копировать цепь   ·   '+net,lambda:copy(net))
        menu.addSeparator()
    def measure():
        w.set_mode('measure')
        b.ruler=[point]
        b.live=None
        b.update()
    xy='X%.5f Y%.5f'%p.local(point)
    action('copy','Копировать '+xy,lambda:copy(xy))
    action('rulers','Измерить отсюда',measure)
    action('aspect-ratio','Вписать плату',b.fit)
    action('layout-sidebar','Переключить панели',w.layout_ui.toggle_all)
    return menu
