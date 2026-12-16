import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from test_cam import application,QApplication,Window,SAMPLE,QTest,Qt,QPoint,QPointF
from PyQt5.QtCore import QSettings,QEvent
from PyQt5.QtGui import QMouseEvent
from toolbar import Settings,Toast
from context_menu import board_menu
import storage


class WorkshopUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        db=QSettings(str(self.folder/'settings.ini'),QSettings.IniFormat)
        settings=patch('workspace.QSettings',return_value=db)
        settings.start()
        self.addCleanup(settings.stop)
        self.w=self.window()

    def window(self):
        w=Window(SAMPLE)
        w.resize(1280,720)
        w.show()
        self.app.processEvents()
        def close():
            w.dirty=False
            w.close()
            w.deleteLater()
            self.app.processEvents()
        self.addCleanup(close)
        return w

    def test_mode_menu_and_exports(self):
        w=self.w
        t=w.toolbar
        for key,title in [('inspect','BoardView'),('assembly','Монтаж'),('','Вид')]:
            t.views[key].trigger()
            self.assertEqual(w.board.mode,key)
            self.assertEqual(t.view.text(),title)
            self.assertTrue(t.views[key].isChecked())
        QTest.keyClick(w.board,Qt.Key_B)
        self.assertEqual(t.view.text(),'BoardView')
        QTest.keyClick(w.board,Qt.Key_Escape)
        self.assertEqual(t.view.text(),'Вид')
        with patch.object(w,'save_view') as save:
            for a,fmt in zip(t.export.menu().actions(),('PNG','PDF')):
                a.trigger()
                save.assert_called_with(fmt)

    def test_project_settings(self):
        from workspace import Stock
        from project import Project
        from PyQt5.QtWidgets import QPushButton
        w=self.w
        original=w.project.name,w.project.stock
        default=w.prefs.stock
        path=self.folder/'board.pcbwork'
        self.assertTrue(w.write(path))
        def configure(d):
            apply=d.findChild(QPushButton)
            d.name.setText('   ')
            self.assertFalse(apply.isEnabled())
            d.name.setText('  Плата 2  ')
            self.assertTrue(apply.isEnabled())
            d.fields[0].setValue(120)
            d.fields[1].setValue(60)
            return True
        with patch.object(Stock,'exec_',configure):w.stock_dialog()
        self.assertTrue(w.dirty)
        self.assertEqual(default,w.prefs.stock)
        w.history(False)
        self.assertEqual((w.project.name,w.project.stock),original)
        self.assertFalse(w.dirty)
        w.history(True)
        self.assertTrue(w.write(path))
        p=Project(path)
        self.assertEqual((p.name,p.job['project'],p.stock),('Плата 2','Плата 2',(120,60)))

    def test_pcb_preview(self):
        from orbit import OrbitView
        from machine_view import Plan
        w=self.w
        b=w.board
        w.set_mode('inspect')
        b.zoomBy(1.7)
        w.select({0})
        state=(b.mode,b.layer,b.zoom,QPointF(b.pan),b.selected.copy())
        w.show3d.click()
        self.app.processEvents()
        v=w.preview3d.view
        self.assertTrue(v.isVisible())
        self.assertIsInstance(v,OrbitView)
        self.assertTrue(issubclass(Plan,OrbitView))
        self.assertFalse(v.approximate)
        self.assertEqual((v.bounds.width(),v.bounds.height()),(70,46))
        self.assertNotEqual(v.faces['T'],v.faces['B'])
        for hole in b.project.holes:
            self.assertTrue(v.cuts.contains(QPointF(*hole.center)))
        for face in v.faces.values():
            self.assertEqual(face.pixelColor(int(face.width()*2.8/70),int(face.height()*2.8/46)).alpha(),0)
        for key in ('bottom','front','back','edge'):
            v.preset(key)
            self.assertFalse(v.grab().isNull())
        self.assertGreater(v.extent.height(),1.6)
        w.preview3d.components.click()
        v.fit()
        self.assertAlmostEqual(v.extent.height(),1.6)
        start=v.pitch
        QTest.mousePress(v,Qt.LeftButton,pos=QPoint(100,100))
        event=QMouseEvent(QEvent.MouseMove,QPointF(120,130),Qt.NoButton,Qt.LeftButton,Qt.NoModifier)
        QApplication.sendEvent(v,event)
        QTest.mouseRelease(v,Qt.LeftButton,pos=QPoint(120,130))
        self.assertGreater(v.pitch,start)
        QTest.keyClick(v,Qt.Key_Escape)
        self.assertTrue(b.isVisible())
        self.assertEqual((b.mode,b.layer,b.zoom,b.pan,b.selected),state)
        self.assertFalse(w.dirty)

    def test_preview_surfaces_and_parts(self):
        from project import Project
        w=self.w
        w.project.bom_rows={'R1':{'DNP':'yes'}}
        w.show3d.click()
        ui=w.preview3d
        v=ui.view
        self.assertTrue(ui.components.isChecked())
        refs={side:{m.ref for m in models} for side,models in v.models.items()}
        self.assertIn('U2',refs['T'])
        self.assertNotIn('R1',refs['T'])
        self.assertIn('C25',refs['B'])
        self.assertFalse(refs['T'] & refs['B'])
        placed=v.grab().toImage()
        ui.components.click()
        self.assertNotEqual(placed,v.grab().toImage())
        self.assertFalse(w.dirty)
        v.zoom=1.6
        v.yaw=.35
        before=v.faces['T']
        ui.colors['mask'].setCurrentIndex(1)
        self.assertNotEqual(before,v.faces['T'])
        ui.colors['silk'].setCurrentIndex(2)
        self.assertTrue(w.dirty)
        self.assertEqual((v.zoom,v.yaw),(1.6,.35))
        path=self.folder/'populated.pcbwork'
        self.assertTrue(w.write(path))
        job=Project(path).job
        self.assertEqual((job['mask'],job['silk']),('#174b91','#ffe36a'))
        w.close_3d()
        w.history(False)
        self.assertEqual(w.project.job['silk'],'#f4f6e8')
        w.open_3d()
        self.assertFalse(ui.components.isChecked())

    def test_preview_drill_only(self):
        w=self.w
        path=self.folder/'board.drl'
        path.write_bytes(w.project.files['04-Original-G85.drl'])
        w.load(path)
        w.show3d.click()
        self.assertFalse(w.preview3d.components.isEnabled())
        self.assertTrue(w.preview3d.view.approximate)
        self.assertIn('Примерный контур',w.preview3d.size.text())
        w.close_3d()
        self.assertFalse(w.preview3d.view.faces)

    def test_workspace(self):
        w=self.w
        for key in ('inspect','assembly','measure',''):
            w.set_mode(key)
            self.app.processEvents()
            self.assertEqual(w.width(),1280)
            self.assertTrue(all(not b.icon().isNull() for b in w.toolbar.buttons))
            # At 1280 px the caption width depends on the system fonts and DPI.
            style=Qt.ToolButtonIconOnly if w.toolbar.width()<w.toolbar.required else Qt.ToolButtonTextUnderIcon
            self.assertTrue(all(b.toolButtonStyle()==style for b in w.toolbar.buttons))
        w.board.setFocus()
        for hidden in [True,False]:
            QTest.keyClick(w.board,Qt.Key_Tab)
            self.assertEqual(w.layout_ui.hidden,hidden)
            self.assertEqual(w.left_scroll.isVisible(),not hidden)
        for full in [True,False]:
            QTest.keyClick(w.board,Qt.Key_F11)
            self.app.processEvents()
            self.assertEqual(w.isFullScreen(),full)
            self.assertEqual(w.toolbar.full.isChecked(),full)

    def test_toolbar_breakpoint(self):
        w=self.w
        toolbar=w.toolbar
        self.assertFalse(toolbar.compact)
        margin=w.width()-toolbar.width()
        for delta,style in [(0,Qt.ToolButtonTextUnderIcon),(-1,Qt.ToolButtonIconOnly),
                            (1,Qt.ToolButtonTextUnderIcon)]:
            width=toolbar.required+delta
            w.resize(width+margin,w.height())
            self.app.processEvents()
            self.assertEqual(toolbar.width(),width)
            self.assertTrue(all(b.toolButtonStyle()==style for b in toolbar.buttons))

    def test_persistence(self):
        w=self.w
        ui=w.layout_ui
        ui.split.setSizes([320,640,310])
        ui.save_widths()
        s=Settings(w)
        s.swap.setChecked(True)
        s.compact.setChecked(True)
        s.left.setChecked(False)
        s.output.setText(str(self.folder))
        s.accept()
        w2=self.window()
        self.assertTrue(w2.layout_ui.swapped)
        self.assertEqual(w2.layout_ui.split.indexOf(w2.layout_ui.panes[0]),2)
        self.assertEqual(w2.layout_ui.sides,[False,True])
        self.assertTrue(w2.right_scroll.isHidden() or not w2.right_scroll.isVisible())
        self.assertEqual(w2.layout_ui.widths,ui.widths)
        self.assertTrue(w2.toolbar.compact)
        from dialogs import output_folder
        self.assertEqual(output_folder(w2),self.folder)

    def test_context_drag(self):
        w=self.w
        b=w.board
        h=w.project.holes[0]
        pos=b.matrix().map(QPointF(*h.center)).toPoint()
        QTest.mouseClick(b,Qt.RightButton,pos=pos)
        menu=w.popup
        self.assertTrue(menu.isVisible())
        next(a for a in menu.actions() if a.text()=='Назначить нулём XY').trigger()
        menu.close()
        self.assertEqual(w.project.origin,0)
        self.assertTrue(w.pending.isVisible())
        w.history(False)
        self.assertFalse(w.dirty)
        self.assertFalse(w.pending.isVisible())
        self.assertIsNone(w.project.origin)
        events=[]
        b.menuRequested.connect(events.append)
        end=pos+QPoint(15,9)
        QTest.mousePress(b,Qt.RightButton,pos=pos)
        self.app.sendEvent(b,QMouseEvent(QEvent.MouseMove,QPointF(end),Qt.NoButton,Qt.RightButton,Qt.NoModifier))
        QTest.mouseRelease(b,Qt.RightButton,pos=end)
        self.assertEqual(events,[])
        self.assertEqual(b.pan,QPointF(15,9))

    def test_pad_menu(self):
        w=self.w
        b=w.board
        pin=next(p for p in w.project.connectivity.pins if p.ref=='U2' and p.number=='1')
        pos=b.matrix().map(QPointF(pin.x,pin.y)).toPoint()
        menu=board_menu(w,pos)
        next(a for a in menu.actions() if a.text().startswith('BoardView')).trigger()
        self.assertEqual(w.inspector.ref,'U2')
        next(a for a in menu.actions() if a.text().startswith('Монтаж')).trigger()
        self.assertEqual(w.assembly.ref,'U2')
        self.assertFalse(w.dirty)

    def test_saved_checkpoint(self):
        w=self.w
        w.change(origin=0)
        self.assertTrue(w.write(self.folder/'work.pcbwork'))
        self.assertFalse(w.pending.isVisible())
        self.assertTrue(w.findChild(Toast).isVisible())
        w.history(False)
        self.assertTrue(w.pending.isVisible())
        w.save_draft()
        self.assertTrue(storage.recovery(w.project))
        w.history(True)
        self.assertFalse(w.pending.isVisible())
        self.assertFalse(storage.recovery(w.project))
