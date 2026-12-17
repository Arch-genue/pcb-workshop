import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PyQt5.QtCore import QSettings,Qt,QPoint
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from calibration import Matrix
from main import application,Window
from fabrication import Fabrication
from machine_jobs import prepare
from machine_view import parse

SAMPLE=Path(__file__).parent/'tests/Practice-LUT.zip'


class Coupons(unittest.TestCase):
    def test_program(self):
        m=Matrix(maximum=1000)
        self.assertEqual(m.dimensions,(42,42))
        self.assertEqual(m.cell(1,2),('B3',10,18,600,100))
        self.assertIn(b'B3,10,18,600,100,',m.table())
        data=m.program()
        self.assertTrue(data.endswith(b'M5\nM2\n'))
        self.assertNotIn(b'Z',data)
        lines,moves=parse(data)
        self.assertTrue(prepare(lines,moves,True,1000))
        self.assertRaises(ValueError,prepare,lines,moves,False,1000)
        self.assertRaises(ValueError,prepare,lines,moves,True,249)
        self.assertEqual(len([s for s in lines if s.startswith('F')]),25)
        for i,s in enumerate(lines):
            if s.startswith('G0 '):self.assertTrue(s.endswith(' S0'))
            if s.startswith('G1 '):self.assertTrue(lines[i-1].startswith('G0 '))
        for name,f,power,segments in m.blocks():
            i,j=ord(name[0])-65,int(name[1])-1
            x,y=2+8*i,2+8*j
            self.assertEqual((f,power),(300+150*j,50+50*i))
            for a,b in segments:
                self.assertEqual(a[1],b[1])
                for u,v in (a,b):self.assertTrue(x<=u<=x+6 and y<=v<=y+6)
            mid=[(a,b) for a,b in segments if abs(a[1]-y-3)<.001]
            self.assertEqual(len(mid),4)
            self.assertAlmostEqual(sum(abs(a[0]-b[0]) for a,b in mid),4.4)

    def test_validation(self):
        for m in (Matrix(),Matrix(maximum=1),Matrix(maximum=100,slow=800,fast=700),
                  Matrix(maximum=1000,high=110),Matrix(maximum=1000,low=25),
                  Matrix(maximum=1000,pitch=0),Matrix(maximum=1000,size=15,pitch=.01,cols=9,rows=9)):
            self.assertRaises(ValueError,m.program)
        single=Matrix(maximum=255,cols=1,rows=1,pattern=1)
        self.assertEqual(single.program().count(b'G1 '),75)
        self.assertEqual(single.cell(0,0)[-1],13)

    def test_workflow(self):
        app=QApplication.instance() or application()
        with tempfile.TemporaryDirectory() as tmp,patch('workspace.QSettings',return_value=QSettings(tmp+'/prefs.ini',QSettings.IniFormat)):
            w=Window()
            w.show()
            app.processEvents()
            w.open_calibration()
            d=w.calibration
            app.processEvents()
            self.assertFalse(d.station.isEnabled())
            self.assertFalse(d.tests.isTabEnabled(1))
            d.fields['maximum'].setValue(1000)
            x,y,step=d.grid.layout_grid()
            QTest.mouseClick(d.grid,Qt.LeftButton,pos=QPoint(round(x+1.5*step),round(y-2.5*step)))
            self.assertEqual(d.grid.selected,(1,2))
            self.assertFalse(d.apply.isEnabled())
            with patch('machine_link.launch') as launch:
                d.station.click()
                launch.assert_called_once_with(d,d.model.program(),'mask-test-5x5.nc',True)
                d.tests.setCurrentIndex(1)
                data=d.program()
                self.assertIn(b'RESOLUTION B3 F600 S100',data)
                lines,moves=parse(data)
                self.assertTrue(prepare(lines,moves,True,1000))
                self.assertEqual([s for s in lines if s.startswith('F')],['F600.000'])
                self.assertTrue(all(s.endswith(' S100') for s in lines if s.startswith('G1 ')))
                d.station.click()
                launch.assert_called_with(d,data,'mask-resolution-B3-F600-S100.nc',True)
                d.tests.setCurrentIndex(0)
            QTest.keyClick(d,Qt.Key_Escape)
            self.assertIs(w.stack.currentWidget(),w.home)
            w.load(SAMPLE)
            w.set_mode('inspect')
            w.toolbar.calibration.trigger()
            self.assertTrue(d.apply.isEnabled())
            d.fields['pitch'].setValue(.1)
            self.assertIsNone(d.grid.selected)
            d.choose(1,2)
            d.apply.click()
            self.assertEqual(w.board.mode,'inspect')
            self.assertFalse(d.isVisible())
            self.assertTrue(w.dirty)
            f=Fabrication(w,1)
            for k,value in dict(max=1000,feed=600,power=100,pitch=.1).items():
                self.assertEqual(f.fields[1][k].value(),value)
            f.reject()
            w.history(False)
            self.assertFalse(w.dirty)
            w.close()
