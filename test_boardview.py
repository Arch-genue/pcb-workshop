import os
import tempfile
import unittest
from pathlib import Path
import json
from PyQt5.QtCore import Qt,QPointF
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from connectivity import Connectivity
from project import Project
from main import Window,application

ROOT=Path(__file__).parent
KIT=ROOT/'tests'/'Practice-LUT.zip'
CAM=ROOT/'tests'/'Practice-CAM.zip'


class TestProbe(unittest.TestCase):
    def test_duplicates_and_underscores(self):
        for path in (KIT,CAM):
            board=Project(path).connectivity
            self.assertEqual((len(board.refs),len(board.nets),len(board.pins)),(56,83,204))
            self.assertEqual(len(board.refs['STATUS_LED']),2)
            self.assertEqual(len(board.refs['USB1']),16)
            self.assertEqual(len(board.sides['B']),26)
            self.assertEqual({board.pins[i].name for i in board.nets['SWCLK']},{'H1.3','U2.49'})

    def test_sides_and_rotation(self):
        doc=json.loads(Project(CAM).files['FlyingProbeTesting.json'])
        doc['lengthUnit']='mm'
        rows=doc['pins']['rows']
        doc['pins']['rows']=[rows[0],rows[5]]
        rows[0][4]='B'
        rows[0][9:11]=[2,0.5]
        rows[0][13]=90
        rows[0][6]=rows[5][6]=''
        c=Connectivity(json.dumps(doc))
        self.assertFalse(c.nets)
        self.assertEqual(c.pin_at('B',(23,-14.2),.01),0)
        self.assertIsNone(c.pin_at('T',(23,-14.2),.01))
        self.assertIsNone(c.pin_at('B',(23.8,-15),.01))


class TestInspector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        cls.temp=tempfile.TemporaryDirectory()
        os.environ['XDG_CONFIG_HOME']=cls.temp.name
        cls.app=QApplication.instance() or application()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.w=Window(KIT)
        self.w.resize(1400,800)
        self.w.show()
        self.app.processEvents()
        self.view=self.w.inspector
        self.board=self.w.board
        self.model=self.view.model

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def pos(self,name):
        pin=next(p for p in self.model.pins if p.name==name)
        return self.board.matrix().map(QPointF(pin.x,pin.y)).toPoint()

    def test_all_pin_centres(self):
        for side in 'TB':
            for i in self.model.sides[side]:
                pin=self.model.pins[i]
                point=(pin.x,pin.y)
                self.assertEqual(self.model.pin_at(side,point,.15),i,pin.name)
                self.assertEqual(self.model.net_at(side,point),pin.net,pin.name)

    def test_mouse_and_search(self):
        QTest.mouseDClick(self.board,Qt.LeftButton,pos=self.pos('USB1.A6'))
        self.app.processEvents()
        self.assertEqual(self.board.mode,'inspect')
        self.assertEqual(self.view.net,'DP_IN')
        self.assertEqual(self.view.links.count(),3)
        self.w.mirror.click()
        QTest.mouseClick(self.board,Qt.LeftButton,pos=self.pos('USB1.A7'))
        self.assertEqual(self.view.net,'DM_IN')
        self.w.find_pin()
        QTest.keyClicks(self.view.search,'POWER_LED')
        self.assertEqual(self.view.search.text(),'POWER_LED')
        self.view.search.setText('u2.49')
        QTest.keyClick(self.view.search,Qt.Key_Return)
        self.assertEqual(self.view.net,'SWCLK')
        self.assertEqual(self.view.pins.count(),64)
        self.assertEqual(self.view.links.count(),2)
        item=self.view.links.item(0)
        QTest.mouseClick(self.view.links.viewport(),Qt.LeftButton,pos=self.view.links.visualItemRect(item).center())
        self.assertEqual(self.view.title.text(),'H1.3')
        self.w.layer('GBL')
        self.assertEqual(self.view.point(self.pos('H1.3')),self.view.active)
        self.board.grab()
        self.assertFalse(self.w.dirty)
        self.w.escape()
        self.w.escape()
        self.w.escape()
        self.assertEqual(self.board.mode,'')

    def test_no_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'holes.drl'
            path.write_bytes(self.w.project.files['04-Original-G85.drl'])
            self.w.modes['inspect'].trigger()
            self.w.load(path)
            self.assertFalse(self.w.modes['inspect'].isEnabled())
            self.assertIsNone(self.view.model)
            self.assertEqual(self.board.mode,'')
            self.assertTrue(self.w.export.isEnabled())

    def test_large_layer_and_pan(self):
        from PyQt5.QtCore import QRectF
        from PyQt5.QtGui import QPainterPath
        m=self.model
        def disk(x,y):
            path=QPainterPath()
            path.addEllipse(QPointF(x,y),.25,.25)
            return path,0,True,False
        pin=m.pins[0]
        artwork=[disk(pin.x,pin.y)]+[disk(100+i%100,100+i//100) for i in range(6001)]
        m.trace({'GTL':artwork},[])
        self.assertEqual(m.net_at('T',(pin.x,pin.y)),pin.net)
        self.w.modes['inspect'].trigger()
        self.board.grab()
        key=self.board.frame.cacheKey()
        self.board.pan+=QPointF(30,40)
        self.board.grab()
        self.assertEqual(self.board.frame.cacheKey(),key)
        self.assertEqual(self.view.point(self.pos(pin.name)),0)
        self.board.wheel_timer.start(80)
        self.board.zoomBy(1.18)
        self.board.grab()
        self.assertEqual(self.board.frame.cacheKey(),key)
        self.board.wheel_timer.stop()
        self.board.grab()
        self.assertNotEqual(self.board.frame.cacheKey(),key)

    def test_ambiguous_island(self):
        from PyQt5.QtGui import QPainterPath
        m=self.model
        a,b=m.pins[:2]
        path=QPainterPath(QPointF(a.x,a.y))
        path.lineTo(b.x,b.y)
        m.trace({'GTL':[(path,.1,False,False)]},[])
        self.assertIn(b.net,m.conflicts[a.net])
        self.assertFalse(m.net_at('T',(a.x,a.y)))
