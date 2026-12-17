import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import math
import tempfile
import unittest
from pathlib import Path
from PyQt5.QtCore import Qt, QPoint, QPointF
from PyQt5.QtTest import QTest
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp()
from main import application, Window, QApplication
SAMPLE=Path(__file__).parent/'tests'/'Practice-LUT.zip'
from project import contour_slots,Project,parse_drl,excellon,route,registration,gcode,Hole,merge_tools
from dialogs import Export,Files,Process


class TestFiles(unittest.TestCase):
    def setUp(self):
        self.p=Project(SAMPLE)

    def test_roundtrip(self):
        p=self.p
        self.assertEqual(len(p.holes),65)
        self.assertEqual(sum(h.kind=='via' for h in p.holes),37)
        self.assertEqual(len(p.groups()),7)
        for expand,key in [(True,'03-Drill-chain.drl'),(False,'04-Original-G85.drl')]:
            data=excellon(p.groups(expand=expand))
            self.assertEqual(data,p.files[key])
            self.assertEqual(len(parse_drl(data)),79 if expand else 65)

    def test_gerber(self):
        p=Project(SAMPLE.with_name('Practice-CAM.zip'))
        self.assertEqual(len(p.holes),65)
        self.assertEqual(sum(h.kind=='via' for h in p.holes),37)
        self.assertEqual(p.groups(),self.p.groups())

    def test_gko(self):
        gko="""%MOMM*%
%FSLAX45Y45*%
G01X2540000Y-254000D02*
G01X2794000Y-254000D01*
G02X2794000Y-381000I0J-63500D01*
G01X2540000Y-381000D01*
G02X2540000Y-254000I0J63500D01*
G01X0Y-4600000D02*
G01X0Y0D01*
G01X7000000Y0D01*
G01X7000000Y-4600000D01*
G01X0Y-4600000D01*"""
        slots=list(contour_slots(gko))
        self.assertEqual(len(slots),1)
        self.assertEqual(slots[0].diameter,1.27)
        self.assertEqual(len(slots[0].points(50)),5)

    def test_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ['holes.json','04-Original-G85.drl','03-Drill-chain.drl']:
                path=Path(tmp)/name
                path.write_bytes(self.p.files[name])
                p=Project(path)
                self.assertEqual(sum(map(len,p.groups().values())),79)
        for bad in [b'M48\nINCH\nT01C0.02\nX1.0Y2.0',b'METRIC\nT01C0.5\nX10000Y20000']:
            with self.assertRaises(ValueError):parse_drl(bad)

    def test_transform(self):
        fn=registration((0,0),(10,0),(3,4),(3,14))
        self.assertAlmostEqual(math.dist(fn((7,1)),(2,11)),0)
        with self.assertRaises(ValueError):registration((0,0),(10,0),(3,4),(3,17))
        with self.assertRaises(ValueError):gcode([(1,2)],1,0,1.5,50,5000,2)
        pts=route([((1,1),None),((9,9),None),((2,2),None)])
        self.assertEqual(pts,[(1,1),(2,2),(9,9)])
        self.assertEqual(gcode(pts,1,3,1.7,50,5000,2).count(b'G1 Z-'),3)

    def test_merge_and_slot(self):
        holes=merge_tools([Hole((0,0),d) for d in (.5,.50012,.52,.53)])
        self.assertEqual([h.diameter for h in holes],[.52,.52,.52,.53])
        h=Hole((0,0),.5,(1,1))
        self.assertEqual(h.points(50)[-1],h.end)
        self.assertGreater(len(h.points(70)),len(h.points(50)))


class TestWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.w=Window(SAMPLE)
        self.w.resize(1280,760)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.dirty=False
        self.w.close()

    def click_hole(self,i,modifier=Qt.NoModifier):
        b=self.w.board
        pos=b.matrix().map(QPointF(*self.w.project.holes[i].center)).toPoint()
        QTest.mouseClick(b,Qt.LeftButton,modifier,pos)

    def test_selection(self):
        w=self.w
        self.click_hole(0)
        self.click_hole(1,Qt.ControlModifier)
        self.assertEqual(w.board.selected,{0,1})
        w.disable.click()
        self.assertFalse(w.project.holes[1].enabled)
        w.undo.click()
        self.assertTrue(w.project.holes[1].enabled)
        w.redo.click()
        self.assertFalse(w.project.holes[0].enabled)
        w.all_enabled(True)
        w.kinds['slot'].click()
        w.sizebox.setValue(.55)
        w.apply.click()
        w.slider.setValue(70)
        self.assertEqual(len(w.board.selected),4)
        self.assertTrue(all(w.project.holes[k].diameter==.55 for k in w.board.selected))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'demo.pcbwork'
            w.change(notes='Тест',done=[True]+w.project.done[1:])
            self.assertTrue(w.write(path))
            p=Project(path)
            self.assertEqual(p.notes,'Тест')
            self.assertEqual(p.holes,w.project.holes)
            self.assertEqual(p.overlap,70)
            self.assertTrue(p.done[0])
            self.assertEqual(p.data,w.project.data)

    def test_table(self):
        w=self.w
        w.tools.item(0,0).setCheckState(Qt.Unchecked)
        self.assertEqual(sum(map(len,w.project.groups().values())),42)
        w.tools.item(0,0).setCheckState(Qt.Checked)
        self.assertEqual(sum(map(len,w.project.groups().values())),79)
        w.tool_click(1,1)
        self.assertEqual(len(w.board.selected),4)
        for tab in w.tabs.values():
            tab.click()
            w.board.grab()
        w.board.zoomBy(2)
        self.assertEqual(w.board.zoom,2)
        w.route.click()
        w.board.grab()

    def test_export(self):
        self.click_hole(0)
        self.click_hole(1,Qt.ControlModifier)
        d=Export(self.w)
        d.scope.setCurrentIndex(1)
        self.assertEqual(len(parse_drl(d.data)),2)
        d.mode.setCurrentIndex(2)
        self.assertFalse(d.savebtn.isEnabled())
        for field,val in zip(d.fields,['3','1.65','50','5000','2']):
            field.setText(val)
        self.assertTrue(d.savebtn.isEnabled())
        self.assertEqual(d.data.count(b'G1 Z-'),2)
        d.ref.setChecked(True)
        self.assertFalse(d.savebtn.isEnabled())
        for field,val in zip(d.coords,[5,6,5,11.78002]):
            field.setText(str(val))
        self.assertFalse(d.savebtn.isEnabled())
        a,b=[self.w.project.holes[i].start for i in d.refs]
        for field,val in zip(d.coords,[5,6,5,6+math.dist(a,b)]):
            field.setText(str(val))
        self.assertTrue(d.savebtn.isEnabled())
        self.assertIn(b'X5.00000Y6.00000',d.data)
        self.assertTrue(Files(self.w).view.isEnabled())
        self.assertEqual(len(Process(self.w).checks),10)

    def test_home_and_last(self):
        w=self.w
        w.go_home()
        self.assertIsNone(w.project)
        self.assertIs(w.stack.currentWidget(),w.home)
        w.home.resume.click()
        self.assertEqual(len(w.project.holes),65)
        w.go_home()
        w.home.clear_recent()
        self.assertFalse(w.prefs.recent)
        self.assertFalse(w.home.resume.isVisible())
        empty=Window()
        self.assertIsNone(empty.project)
        self.assertIs(empty.stack.currentWidget(),empty.home)
        empty.close()

    def test_origin_mirror_measure_and_checks(self):
        w=self.w
        p=w.project
        w.mirror.click()
        w.modes['measure'].click()
        self.click_hole(0)
        self.click_hole(1)
        self.assertEqual(w.board.ruler,[h.center for h in p.holes[:2]])
        w.board.grab()
        w.modes['zero'].click()
        self.click_hole(0)
        self.assertEqual(p.origin,0)
        self.assertEqual(p.g92(0),'G92 X0.000000 Y0.000000')
        w.gcopy.click()
        self.assertEqual(self.app.clipboard().text(),p.g92(0))
        w.mirror.click()
        self.click_hole(1)
        self.assertEqual(p.g92(1),'G92 X3.000000 Y0.000000')
        d=Export(w)
        self.assertEqual(parse_drl(d.data)[0].start,(0,0))
        d.mode.setCurrentIndex(2)
        for f,value in zip(d.fields,['2','1.65','50','5000','2']):f.setText(value)
        self.assertIn(b'X0.00000Y0.00000',d.data)
        self.assertNotIn(b'G92',d.data)
        w.modes['via'].click()
        self.click_hole(0)
        self.assertEqual(p.soldered,{0})
        w.undo.click()
        self.assertFalse(p.soldered)
        w.redo.click()
        w.change(stock=(120,80))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'board.pcbwork'
            self.assertTrue(w.write(path))
            saved=Project(path)
            self.assertEqual(saved.soldered,{0})
            self.assertEqual(saved.origin,0)
            self.assertEqual(saved.stock,(120,80))

    def test_tools_and_presets(self):
        from workspace import Tools
        w=self.w
        d=Tools(w)
        d.table.setRowCount(0)
        d.from_board()
        self.assertEqual(d.table.rowCount(),7)
        d.table.item(0,2).setText('50,5')
        d.table.item(0,3).setText('5000')
        d.commit()
        w.refresh()
        dlg=Export(w)
        dlg.mode.setCurrentIndex(2)
        self.assertEqual([x.text() for x in dlg.fields[2:4]],['50.5','5000'])
        w.select({0})
        w.use_tool(2)
        self.assertEqual(w.project.holes[0].diameter,.6)
        w.prefs.tools=[]
        w.prefs.store()

    def test_dxf(self):
        from drawing import dxf
        p=self.w.project
        p.origin=0
        data=dxf(p,True,True).decode().splitlines()
        self.assertEqual(data.count('CIRCLE'),61)
        self.assertEqual(data.count('ARC'),8)
        self.assertEqual(data.count('LINE'),16)
        self.assertIn('0.000000',data)
        self.assertNotIn('CIRCLE',dxf(p,False).decode())
