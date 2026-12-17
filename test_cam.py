import os
import tempfile
import unittest
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp()
from PyQt5.QtCore import Qt,QPointF,QPoint
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from main import application,Window
from dialogs import Process,Export
from fabrication import Fabrication,pdf
from project import Project
import cam

SAMPLE=Path(__file__).parent/'tests/Practice-LUT.zip'


class Production(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.w=Window(SAMPLE)
        self.w.show()
        self.app.processEvents()
        self.p=self.w.project
        self.layers=self.w.board.layers
        self.d=Fabrication(self.w)

    def tearDown(self):
        self.d.reject()
        self.w.dirty=False
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_view_colors(self):
        from PyQt5.QtCore import QTimer
        from PyQt5.QtGui import QColor
        w=self.w
        original=w.board.grab().toImage()
        def choose(key,value,confirm):
            def select():
                dialog=self.app.activeModalWidget()
                dialog.setCurrentColor(QColor(value))
                if confirm:dialog.accept()
                else:dialog.reject()
            QTimer.singleShot(0,select)
            w.colors[key].click()
        choose('mask','#263481',False)
        self.assertFalse(w.dirty)
        self.assertEqual(original,w.board.grab().toImage())
        choose('mask','#263481',True)
        blue=w.board.grab().toImage()
        self.assertNotEqual(original,blue)
        choose('silk','#ff3500',True)
        self.assertNotEqual(blue,w.board.grab().toImage())
        w.undo.click()
        self.assertEqual(blue,w.board.grab().toImage())
        w.redo.click()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'colors.pcbwork'
            w.project.save(path)
            job=Project(path).job
            self.assertEqual((job['mask'],job['silk']),('#263481','#ff3500'))

    def test_view_capture(self):
        from dialogs import snapshot_bytes
        from PyQt5.QtGui import QImage
        w=self.w
        b=w.board
        w.mirror.click()
        b.zoomBy(1.7)
        for mode in ('','inspect'):
            w.set_mode(mode)
            self.app.processEvents()
            if mode:w.inspector.click(b.matrix().map(QPointF(*self.p.holes[0].center)).toPoint())
            image=QImage.fromData(snapshot_bytes(b,'PNG'))
            self.assertEqual(image,b.grab().toImage().convertToFormat(image.format()))
            document=snapshot_bytes(b,'PDF')
            self.assertTrue(document.startswith(b'%PDF'))
            self.assertNotIn(b'/Subtype /Image',document)
        self.assertFalse(w.dirty)

    def test_view_colors(self):
        from PyQt5.QtCore import QTimer
        from PyQt5.QtGui import QColor
        w=self.w
        original=w.board.grab().toImage()
        def choose(key,value,confirm):
            def select():
                dialog=self.app.activeModalWidget()
                dialog.setCurrentColor(QColor(value))
                if confirm:dialog.accept()
                else:dialog.reject()
            QTimer.singleShot(0,select)
            w.colors[key].click()
        choose('mask','#263481',False)
        self.assertFalse(w.dirty)
        self.assertEqual(original,w.board.grab().toImage())
        choose('mask','#263481',True)
        blue=w.board.grab().toImage()
        self.assertNotEqual(original,blue)
        choose('silk','#ff3500',True)
        self.assertNotEqual(blue,w.board.grab().toImage())
        w.undo.click()
        self.assertEqual(blue,w.board.grab().toImage())
        w.redo.click()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'colors.pcbwork'
            w.project.save(path)
            job=Project(path).job
            self.assertEqual((job['mask'],job['silk']),('#263481','#ff3500'))

    def test_view_capture(self):
        from dialogs import snapshot_bytes
        from PyQt5.QtGui import QImage
        w=self.w
        b=w.board
        w.mirror.click()
        b.zoomBy(1.7)
        for mode in ('','inspect'):
            w.set_mode(mode)
            self.app.processEvents()
            if mode:w.inspector.click(b.matrix().map(QPointF(*self.p.holes[0].center)).toPoint())
            image=QImage.fromData(snapshot_bytes(b,'PNG'))
            self.assertEqual(image,b.grab().toImage().convertToFormat(image.format()))
            document=snapshot_bytes(b,'PDF')
            self.assertTrue(document.startswith(b'%PDF'))
            self.assertNotIn(b'/Subtype /Image',document)
        self.assertFalse(w.dirty)

    def test_hotkeys(self):
        b=self.w.board
        QTest.keyClick(b,Qt.Key_I)
        self.assertEqual(b.mode,'measure')
        QTest.mouseClick(b,Qt.LeftButton,Qt.AltModifier,QPoint(100,100))
        QTest.mouseClick(b,Qt.LeftButton,Qt.AltModifier|Qt.ShiftModifier,QPoint(202,167))
        (x,y),(u,v)=b.ruler
        self.assertAlmostEqual(abs(x-u),abs(y-v))
        QTest.keyClick(b,Qt.Key_B)
        self.assertEqual(b.mode,'inspect')
        self.w.inspector.search.setFocus()
        self.app.processEvents()
        QTest.keyClicks(self.w.inspector.search,'ib')
        self.assertEqual(self.w.inspector.search.text(),'ib')

    def test_sheet(self):
        d=self.d
        self.assertEqual(d.paper,(297,210))
        for kind in (0,1,2):
            d.fields[0]['kind'].setCurrentIndex(kind)
            d.fields[0]['side'].setCurrentIndex(1)
            d.refresh()
            self.assertTrue(pdf(d.paper,d.canvas.paint).startswith(b'%PDF'))
        d.fields[0]['dx'].setValue(300)
        d.refresh()
        self.assertFalse(d.savebtn.isEnabled())

    def test_sheet_fill(self):
        d=self.d
        f=d.fields[0]
        f['fill'].setCurrentIndex(1)
        d.refresh()
        self.assertEqual(d.paper,(210,297))
        self.assertIn('-x5.pdf',d.filename)
        self.assertTrue(pdf(d.paper,d.canvas.paint).startswith(b'%PDF'))
        f['side'].setCurrentIndex(1)
        d.refresh()
        self.assertIn('-x10.pdf',d.filename)
        f['fill'].setCurrentIndex(2)
        d.refresh()
        self.assertEqual(d.paper,(297,210))
        self.assertIn('-x8.pdf',d.filename)
        f['dx'].setValue(300)
        d.refresh()
        self.assertFalse(d.savebtn.isEnabled())

    def test_registration(self):
        d=self.d
        d.mode.setCurrentIndex(2)
        d.fields[2]['source'].setCurrentIndex(1)
        d.place(QPointF(*self.p.holes[0].center))
        self.assertFalse(self.p.job['refs'])
        d.place(QPointF(-8,-5))
        self.assertEqual(len(self.p.job['refs']),1)
        d.fields[2]['source'].setCurrentIndex(0)
        idx=next(i for i,h in enumerate(self.p.holes) if not h.end and h.diameter>=.8)
        d.place(QPointF(*self.p.holes[idx].center))
        self.assertEqual(self.p.job['refs'][1][2],idx)
        self.p.origin=idx
        d.fields[2]['speed'].setValue(600)
        d.fields[2]['plunge'].setValue(25)
        d.refresh()
        self.assertIn(b'G0 X0.00000Y0.00000',d.data)
        self.assertIn(b'M3 S600',d.data)
        self.assertNotIn(b'M4',d.data)
        self.assertEqual(d.data.count(b'G1 Z-1.7000'),2)
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'board.pcbwork'
            self.p.save(file)
            self.assertEqual(self.p.job,Project(file).job)

    def test_polarity(self):
        edge=cam.outline(self.layers)
        mask=cam.artwork(self.p,self.layers,'T','S')
        lines=list(cam.hatch(edge,mask,.1,False))
        negative=list(cam.hatch(edge,mask,.1,True))
        self.assertAlmostEqual(sum(abs(a[0]-b[0]) for a,b in lines+negative),70*460,places=3)
        for h in self.p.holes:
            if h.kind=='via':
                x,y=h.center
                self.assertTrue(any(abs(y-a[1])<.051 and min(a[0],b[0])<=x<=max(a[0],b[0]) for a,b in lines))
        data=cam.laser(self.p,[((2,-4),(3,-4))],'B',300,50,1000)
        self.assertIn(b'M4 S0',data)
        self.assertIn(b'G0 X-2.00000Y-4.00000 S0',data)
        self.assertNotIn(b'G1 Z',data)
        self.assertTrue(data.endswith(b'M5\nM2\n'))
        with self.assertRaises(ValueError):cam.laser(self.p,lines,'T',100,1100,1000)

    def test_milling(self):
        paths=cam.mill_paths(self.p,self.layers,.4,True,True)
        self.assertEqual(len(paths),5)
        self.assertAlmostEqual(min(x for x,y in paths[-1]),-.2)
        self.assertAlmostEqual(max(x for x,y in paths[-1]),70.2)
        self.assertEqual(paths[-1][0],paths[-1][-1])
        with self.assertRaises(ValueError):cam.mill_paths(self.p,self.layers,.8,True,True)
        data=cam.spindle(paths,3,1.7,.15,30,80,900,2)
        self.assertEqual(data.count(b'G1 Z-'),60)
        self.assertTrue(data.endswith(b'G0 Z3.0000\nM5\nM2\n'))
        bridges=cam.split_tabs(paths[-1],2.4)[1::2]
        self.assertEqual(len(bridges),4)
        program=cam.spindle(paths,3,1.7,.1,30,80,900,2,2.4)
        self.assertIn(b'Z-1.2000',program)
        self.assertGreater(program.count(b'Z-1.7000'),len(paths))

    def test_silk(self):
        d=self.d
        d.mode.setCurrentIndex(4)
        d.place(QPointF(35,-20))
        self.assertFalse(self.p.job['marks'])
        b=self.w.board
        QTest.keyClick(b,Qt.Key_T)
        self.assertEqual(b.mode,'text')
        self.assertEqual(self.w.side_tabs.currentIndex(),2)
        QTest.keyClicks(self.w.text_input,'FIB-T-{id}')
        self.assertEqual(self.w.text_input.text(),'FIB-T-{id}')
        pt=b.matrix().map(QPointF(35,-20)).toPoint()
        QTest.mouseClick(b,Qt.LeftButton,Qt.NoModifier,pt)
        self.assertEqual(len(self.p.job['marks']),1)
        number=self.p.job['serial']
        self.assertEqual(number,0)
        self.assertEqual(cam.marking(self.p.job,"PCB-{id}"),"PCB-0001")
        QTest.keyClick(b,Qt.Key_Z,Qt.ControlModifier)
        self.assertFalse(self.p.job['marks'])
        QTest.keyClick(b,Qt.Key_Y,Qt.ControlModifier)
        self.assertEqual(number,self.p.job['serial'])
        self.assertEqual(len(self.p.job['marks']),1)
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'board.pcbwork'
            self.p.save(file)
            self.assertEqual(self.p.job,Project(file).job)

    def test_layer_visibility(self):
        w=self.w
        b=w.board
        self.assertEqual(b.shown,{'GKO','DRL','GTL','GTO'})
        before=b.grab().toImage()
        w.eyes['GTO'].click()
        self.assertNotEqual(before,b.grab().toImage())
        w.eyes['GTO'].click()
        self.assertEqual(before,b.grab().toImage())
        w.solo['GTO'].click()
        self.assertEqual(b.shown,{'GTO'})
        w.eyes['GBL'].click()
        w.set_mode('inspect')
        w.layer('GTL')
        w.set_mode('')
        self.assertEqual(b.shown,{'GTO','GBL'})
        self.assertFalse(w.dirty)

    def test_edit_mark(self):
        w=self.w
        w.side_tabs.setCurrentIndex(2)
        w.text_input.setText('ABC')
        w.place_mark(-10,-5)
        self.assertFalse(self.p.job['marks'])
        w.place_mark(20,-12)
        w.mark_list.setCurrentIndex(1)
        w.text_side.setCurrentIndex(1)
        w.text_height.setValue(2)
        w.place_mark(35,-9)
        self.assertEqual(self.p.job['marks'],[['B',35,-9,'ABC',2]])
        self.assertIn('GBO',w.board.shown)
        w.delete_mark()
        self.assertFalse(self.p.job['marks'])
        w.undo.click()
        self.assertIn('GBO',w.board.shown)
        w.undo.click()
        self.assertEqual(self.p.job['marks'],[['T',20,-12,'ABC',1.2]])
        w.redo.click()
        self.assertEqual(self.p.job['marks'][0][0],'B')
        w.redo.click()
        self.assertFalse(self.p.job['marks'])

    def test_route_card(self):
        d=Process(self.w)
        d.log.setPlainText('Проверено')
        d.complete()
        self.assertEqual(d.stages[0][0],'Проверено')
        self.assertTrue(d.stages[0][1])
        self.assertEqual(d.list.currentRow(),1)
        self.assertTrue(d.checks[0])
        self.assertEqual(d.log.toPlainText(),'')

    def test_skip_optional_stages(self):
        from unittest.mock import patch
        d=Process(self.w)
        for _ in range(3):d.complete()
        self.assertEqual(d.title.text().split('  ')[0],'Паяльная маска')
        d.log.setPlainText('Позже')
        d.skip.click()
        self.assertEqual(d.title.text(),'Сверление и пазы')
        d.complete()
        d.complete()
        self.assertEqual(d.list.currentRow(),6)
        d.skip.click()
        self.assertEqual(d.list.currentRow(),7)
        self.assertEqual(d.progress.maximum(),8)
        self.assertEqual(d.progress.value(),5)
        for _ in range(3):d.complete()
        self.assertEqual(d.progress.value(),8)
        with patch('main.Process',return_value=d),patch.object(d,'exec_',return_value=True):
            self.w.process_dialog()
        self.assertIn('8/8',self.w.process.text())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'route.pcbwork'
            self.p.save(path)
            restored=Project(path)
            self.assertEqual(restored.job['skipped'],['mask','silk'])
        d=Process(self.w)
        d.list.setCurrentRow(3)
        self.assertEqual(d.log.toPlainText(),'Позже')
        d.skip.click()
        self.assertEqual(d.progress.maximum(),9)
        self.assertFalse(d.checks[3])
        self.assertEqual(d.skipped,{'silk'})

    def test_migrate_route(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.pcbwork'
            self.p.save(path)
            state=self.p.state()
            state['done']=[True]*5+[False]*4
            state['job'].pop('skipped')
            state['job']['stages']=[[str(i),'date'+str(i)] for i in range(9)]
            restored=Project(path,draft=json.dumps(state))
            self.assertEqual(restored.done[3:7],[False,True,True,False])
            self.assertEqual(restored.job['stages'][3:7],[['5','date5'],['3','date3'],['4','date4'],['','']])
            self.assertEqual(restored.job['stages'][-1],['8','date8'])
            restored.save(path)
            self.assertEqual(Project(path).done,restored.done)

    def test_via_focus(self):
        b=self.w.board
        self.w.set_layers({'GTL','GKO'})
        before=b.grab().toImage()
        self.w.set_mode('via')
        focused=b.grab().toImage()
        self.assertLess(focused.pixelColor(b.rect().center()).lightness(),before.pixelColor(b.rect().center()).lightness())
        for i,h in enumerate(self.p.holes):
            point=b.matrix().map(QPointF(*h.center))
            self.assertEqual(b.hit(point),i if h.kind=='via' else None)
        pos=b.matrix().map(QPointF(*self.p.holes[0].center)).toPoint()
        QTest.mouseClick(b,Qt.LeftButton,pos=pos)
        self.assertIn(0,self.p.soldered)
        self.assertNotEqual(focused,b.grab().toImage())
        self.w.set_mode('')
        self.assertEqual(before,b.grab().toImage())

    def test_grbl_drill(self):
        d=Export(self.w)
        d.mode.setCurrentIndex(3)
        for f,value in zip(d.fields,['3','1.65','50','800','2']):f.setText(value)
        self.assertTrue(d.savebtn.isEnabled())
        self.assertIn(b'M3 S800',d.data)
        self.assertNotIn(b'G61.1',d.data)
