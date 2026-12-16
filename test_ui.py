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
