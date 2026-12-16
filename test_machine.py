import os
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import cam
from machine import Machine
from machine_view import parse
from main import application
from project import Project
from test_cam import SAMPLE


class MachineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.w=Machine()
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.close)

    def test_cam(self):
        w=self.w
        data=cam.spindle([[(4,2)],[(10,3)]],3,1.7,1.7,40,100,500,2)
        w.load(data,'board.nc')
        self.assertEqual(w.lines,data.decode().splitlines())
        self.assertEqual(w.plan.bounds.getCoords(),(4,2,10,3))
        self.assertFalse(w.plan.paths[2].isEmpty())
        w.position.setValue(len(w.moves))
        self.assertEqual(w.xyz,[10,3,3])
        w.page(2)
        self.assertEqual(w.plan.probe,(7,5))
        laser=cam.laser(Project(SAMPLE),[((4,2),(6,2))],'B',300,50,1000)
        w.load(laser,'laser.nc')
        self.assertTrue(w.laser)
        self.assertIsNone(w.plan.probe)
        self.assertEqual(w.moves[-1][-1],(-6,2,0))
        w.modes[0].click()
        self.assertEqual(w.lines,laser.decode().splitlines())
        w.play.click()
        self.assertTrue(w.timer.isActive())
        w.stop()
        self.assertFalse(w.timer.isActive())

    def test_keys_and_mdi(self):
        w=self.w
        QTest.keyClick(w,Qt.Key_Right)
        self.assertEqual(w.xyz,[0,0,0])
        w.keys.click()
        QTest.keyClick(w,Qt.Key_Right)
        self.assertEqual(w.xyz,[1,0,0])
        w.zero([0])
        self.assertEqual(w.work[0].text(),'0.000')
        w.mdi.setFocus()
        w.mdi.setText('G90')
        QTest.keyClick(w.mdi,Qt.Key_Left)
        QTest.keyClick(w.mdi,Qt.Key_Return)
        self.assertEqual(w.xyz,[1,0,0])
        self.assertIn('G90',w.log.toPlainText())

    def test_unsupported(self):
        for line in (b'G2 X1 Y2',b'G91 G1 X2',b'G20 G1 X1',b'G54',b'G1 X1 X2'):
            with self.assertRaises(ValueError):
                parse(line)

    def test_transfer(self):
        from dialogs import Export
        from main import Window
        window=Window(SAMPLE)
        self.addCleanup(window.close)
        d=Export(window)
        self.assertTrue(d.machine.isHidden())
        d.mode.setCurrentIndex(3)
        self.assertFalse(d.machine.isHidden())
        for field,value in zip(d.fields,['3','1.65','50','500','2']):
            field.setText(value)
        self.assertTrue(d.machine.isEnabled())
        with patch('machine_link.subprocess.Popen') as launch, patch('machine_link.threading.Thread') as thread:
            d.machine.click()
            self.assertEqual(launch.call_args.args[0][-2:],['--stdin',d.filename])
            self.assertEqual(thread.call_args.kwargs['args'][1],d.data)
        d.fields[0].clear()
        self.assertFalse(d.machine.isEnabled())

    def test_arcs_and_orbit(self):
        data=b'G90 G21 G17\nG0 X1 Y0\nG3 X0 Y1 I-1 J0 Z-1\nG2 X1 Y0 R1\n'
        _,moves=parse(data)
        self.assertGreater(len(moves),30)
        self.assertEqual(moves[-1][3],(1,0,-1))
        self.assertRaises(ValueError,parse,b'G2 X2 Y0 R0.5')
        self.w.load(data,'arc.nc')
        self.w.plan.set_3d(True)
        self.assertFalse(self.w.plan.grab().isNull())
        self.assertIsNotNone(self.w.plan.cache)

    def test_no_sample_run(self):
        self.assertTrue(self.w.sample)
        self.assertFalse(self.w.start_btn.isEnabled())
        self.assertFalse(self.w.outline_btn.isEnabled())

    def test_cam_transfer(self):
        from fabrication import Fabrication
        from main import Window
        window=Window(SAMPLE)
        self.addCleanup(window.close)
        dialog=Fabrication(window)
        self.assertTrue(dialog.machine.isHidden())
        dialog.mode.setCurrentIndex(1)
        dialog.fields[1]['feed'].setValue(300)
        dialog.fields[1]['max'].setValue(1000)
        dialog.fields[1]['power'].setValue(80)
        dialog.refresh()
        self.assertTrue(dialog.machine.isEnabled(),dialog.info.text())
        with patch('machine_link.launch') as launch:
            dialog.machine.click()
            launch.assert_called_once_with(dialog,dialog.data,dialog.filename,True)
        dialog.schedule()
        self.assertFalse(dialog.machine.isEnabled())
        dialog.reject()
