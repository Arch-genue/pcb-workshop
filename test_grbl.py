"""GRBL tests with an isolated Linux PTY. Never touches a physical UART."""
import os
import time
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt5.QtCore import QRectF, Qt, QEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from grbl import Controller, QSerialPort, command
from machine_jobs import HeightMap,probe_z,prepare,outline
from machine import Machine
from machine_view import parse
from main import application
import cam


IDLE='<Idle|MPos:10,20,3|WCO:10,20,0|FS:0,0|Ov:100,100,100>'
PROGRAM=cam.spindle([[(0,0),(10,10)]],3,1,1,30,100,500,2)


class Tests(unittest.TestCase):
    def test_strip(self):
        self.assertEqual(command('G1 X1 (?!~) ; !'),'G1X1')
        for s in ('G1 X!2','G1X1\x18','A'*80,'G0X1\nM3'):
            self.assertRaises(ValueError,command,s)

    def test_map(self):
        c=Controller()
        c.status(IDLE[1:-1].split('|'))
        surface=HeightMap(QRectF(0,0,10,10),2,2,c.wco)
        gen=surface.measure(c,5,20,0)
        self.assertEqual(next(gen),'M5')
        next(gen)
        for i,j,x,y in surface.points():
            self.assertIn(f'X{x:.5f}',next(gen))
            self.assertIn('G38.2',next(gen))
            c.contact=(10+x,20+y,.1*i+.2*j)
            self.assertEqual(next(gen),'G0 Z3.00000')
        self.assertRaises(StopIteration,next,gen)
        self.assertAlmostEqual(surface.correction(5,5),.15)
        self.assertRaises(ValueError,surface.correction,1,11)
        lines,moves=parse(PROGRAM)
        codes=[s for _,s in prepare(lines,moves,False,1000,surface)]
        self.assertIn('G1X10.00000Y10.00000Z-0.70000',codes)
        self.assertRaises(ValueError,prepare,lines,moves,True,1000)
        self.assertRaises(ValueError,prepare,lines,moves,False,100)
        frame=outline(QRectF(1,2,10,10),500)
        self.assertEqual(frame[0],'M5')
        self.assertEqual(frame[-1],frame[2])
        lit=outline(QRectF(1,2,10,10),500,True)
        self.assertEqual(lit,frame[:2]+[frame[2]+' S0','M4 S0']+
                         [line+' S1' for line in frame[3:]]+['M5 S0','G0'])


@unittest.skipUnless(QSerialPort and hasattr(os,'openpty'),'Нужен QtSerialPort и PTY')
class SerialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.master,self.slave=os.openpty()
        self.addCleanup(os.close,self.master)
        self.addCleanup(os.close,self.slave)
        os.set_blocking(self.master,False)
        from PyQt5.QtCore import QSettings
        import tempfile
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch('machine_controls.QSettings',return_value=QSettings(tmp.name+'/test.ini',QSettings.IniFormat)):
            self.w=Machine()
        self.w.show()
        self.addCleanup(self.w.close)
        self.c=self.w.c
        self.addCleanup(self.c.disconnect_port)
        self.c.connect_port(os.ttyname(self.slave),115200)
        self.c.poll.stop()
        self.expect(b'?')
        self.tell(IDLE)
        self.expect(b'$I\n')
        self.tell('[VER:1.1h.20190825:]','ok')
        self.expect(b'$$\n')
        self.tell('$13=0','$30=1000','$32=0','ok')
        self.expect(b'$G\n')
        self.tell('[GC:G0 G54 G17 G21 G90 G94 M5 M9 T0 F0 S0]','ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)

    def start_aim(self):
        self.w.switch(1)
        self.c.settings.update({31:0,32:1})
        self.w.sync()
        with patch('machine_controls.confirm',return_value=True):
            self.w.aim_btn.click()
        self.expect(b'M5S0\n')

    def test_aim(self):
        self.assertRaises(ValueError,self.c.aim)
        self.start_aim()
        self.tell('ok')
        self.expect(b'G1M3S1F100\nG4P1\nM5S0\nG0\n')
        self.tell('ok','ok','ok','ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)
        self.w.lit_frame.setChecked(True)
        self.w.switch(0)
        self.assertFalse(self.w.lit_frame.isChecked())

    def test_aim_override_changed(self):
        self.start_aim()
        self.tell(IDLE.replace('100>','110>'),'ok')
        self.expect(b'\x18')

    def test_aim_abort(self):
        self.start_aim()
        self.tell('ok')
        self.expect(b'G1M3S1F100\nG4P1\nM5S0\nG0\n')
        self.c.hold()
        self.expect(b'\x18')

    def test_lit_outline(self):
        self.c.settings.update({31:0,32:1})
        self.w.switch(1)
        self.w.load(b'(GRBL 1.1 LASER)\nM5\nG21 G90\nM4 S0\nG0 X1 Y2\nG1 X3 Y5 S30 F200\nM5\nM2','test.nc')
        self.assertFalse(self.w.lit_frame.isChecked())
        self.w.lit_frame.click()
        with patch('machine_controls.confirm',return_value=True):
            self.w.outline_btn.click()
        self.assertEqual(self.c.task,'Обход')
        for s in outline(self.w.plan.bounds,self.w.feed.value(),True):
            self.expect((command(s)+'\n').encode())
            self.tell('ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)

    def test_aim_timeout(self):
        self.start_aim()
        self.c.started-=3
        self.c.tick()
        self.expect(b'\x18')

    def tell(self,*lines):
        os.write(self.master,('\r\n'.join(lines)+'\r\n').encode())
        QTest.qWait(15)

    def expect(self,expected):
        data=b''
        for _ in range(50):
            self.app.processEvents()
            try:
                data+=os.read(self.master,4096)
            except BlockingIOError:
                pass
            if len(data)>=len(expected):
                break
            QTest.qWait(3)
        self.assertEqual(data,expected)

    def test_program(self):
        self.w.load(PROGRAM,'test.nc')
        self.assertTrue(self.w.start_btn.isEnabled())
        with patch('machine_controls.confirm',return_value=True):
            self.w.start_job()
        for n,line in self.w.active_lines.copy():
            self.expect((line+'\n').encode())
            self.tell('ok')
        self.expect(b'?')
        self.tell('<Run|MPos:11,25,3|Pn:XP|FS:120,500|Ov:110,50,90|A:S>')
        self.assertEqual(self.c.task,'УП')
        self.assertEqual(self.c.pins,'XP')
        self.assertEqual(self.c.work,(1,5,3))
        self.assertEqual(self.c.overrides,['110','50','90'])
        self.tell(IDLE)
        self.assertTrue(self.c.ready)

    def test_hold(self):
        self.c.start('УП',['G0X1','G0X2'])
        self.expect(b'G0X1\n')
        self.c.hold()
        self.expect(b'!')
        self.tell('ok','<Hold:0|MPos:10,20,3>')
        self.assertFalse(self.c.pending)
        self.c.resume()
        self.expect(b'~G0X2\n')
        self.tell('error:20')
        self.expect(b'\x18')
        self.assertFalse(self.c.task)

    def test_keyboard(self):
        self.w.keys.click()
        self.w.continuous.click()
        QTest.keyPress(self.w,Qt.Key_Right)
        self.expect(b'$J=G91G21X0.70833F500\n')
        QTest.keyRelease(self.w,Qt.Key_Right)
        self.expect(b'\x85')
        self.tell('ok',IDLE)
        self.assertFalse(self.w.held)
        self.w.jog_down((1,0,0))
        self.expect(b'$J=G91G21X0.70833F500\n')
        self.app.sendEvent(self.w,QEvent(QEvent.WindowDeactivate))
        self.expect(b'\x85')
        self.assertFalse(self.w.jog_clock.isActive())

    def test_timeout(self):
        self.c.last=time.monotonic()-10
        self.c.tick()
        self.assertIsNone(self.c.port)
        self.assertFalse(self.w.start_btn.isEnabled())

    def test_probe(self):
        for good in (True,False):
            self.c.start('Щуп',probe_z(self.c,5,25,1.5,2))
            for line in ['M5','G21G94G54G91','G38.2Z-5.0000F25']:
                self.expect((line+'\n').encode())
                if 'G38.' not in line:self.tell('ok')
            if good:
                self.tell('[PRB:10.000,20.000,0.250:1]','ok')
                for line in ['G90','G53G0Z2.2500','G10L20P1Z3.5000']:
                    self.expect((line+'\n').encode())
                    self.tell('ok')
                self.expect(b'?')
                self.tell(IDLE)
            else:
                self.tell('[PRB:0,0,0:0]','ok')
                self.expect(b'\x18')
                self.assertFalse(self.c.task)

    def test_alarm(self):
        self.c.start('УП',['G0X1','G0X2'])
        self.expect(b'G0X1\n')
        self.tell('ALARM:1','ok')
        self.assertFalse(self.c.task)
        self.assertFalse(self.c.ready)
        self.assertFalse(self.w.start_btn.isEnabled())
        self.assertTrue(self.w.unlock.isEnabled())
        self.assertRaises(ValueError,self.c.start,'УП',['M3'])

    def test_parameters_and_mdi(self):
        self.c.start('Настройки',['$32=1','$$','$G'])
        self.expect(b'$32=1\n')
        self.tell('ok')
        self.expect(b'$$\n')
        self.tell('$32=1','ok')
        self.expect(b'$G\n')
        self.tell('[GC:G54 G17 G21]','ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertFalse(self.w.submit('УП',['M3'],mode=True))
        self.w.mdi.setText('G0 X2')
        with patch('machine_controls.confirm',return_value=True):
            self.w.manual()
        self.expect(b'G0X2\n')
        self.tell('ok')
        self.expect(b'$G\n')
        self.tell('ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)

    def test_laser(self):
        self.c.settings[32]=1
        self.w.load(b'(GRBL 1.1 LASER)\nM5\nG21 G90\nM4 S0\nG0 X1 Y2\nG1 X3 Y2 S30 F200\nM5\nM2','test.nc')
        self.assertTrue(self.w.laser)
        with patch('machine_controls.confirm',return_value=True):
            self.w.start_job()
        self.assertEqual(self.c.task,'УП')
        for line in ['M5','G21G17G90G94G54S0','M5','G21G90','M4S0','G0X1Y2','G1X3Y2S30F200','M5','M2']:
            self.expect((line+'\n').encode())
            self.tell('ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)

    def test_confirmation(self):
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QDialogButtonBox
        observed=[]
        def inspect():
            dialog=self.app.activeModalWidget()
            ok=dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            observed.append(ok.isEnabled())
            dialog.reject()
        QTimer.singleShot(0,inspect)
        self.w.probe_dialog(False)
        self.assertEqual(observed,[False])
        self.assertFalse(self.c.task)
        self.tell('<Idle|MPos:10,20,3|Pn:P>')
        self.assertFalse(self.w.submit('Щуп',['G38.2Z-1F10']))
        self.assertFalse(self.c.task)

    def test_grid(self):
        surface=HeightMap(QRectF(0,0,10,10),2,2,self.c.wco)
        self.c.start('Карта',surface.measure(self.c,5,20,0))
        for line in ('M5','G21G90G54G94'):
            self.expect((line+'\n').encode())
            self.tell('ok')
        for i,j,x,y in surface.points():
            self.expect(f'G0X{x:.5f}Y{y:.5f}\n'.encode())
            self.tell('ok')
            self.expect(b'G38.2Z-2.00000F20\n')
            self.tell(f'[PRB:{10+x},{20+y},{.1*i+.2*j}:1]','ok')
            self.expect(b'G0Z3.00000\n')
            self.tell('ok')
        self.expect(b'?')
        self.tell(IDLE)
        self.assertTrue(self.c.ready)
        self.assertAlmostEqual(surface.correction(5,5),.15)

    def test_device_loss(self):
        # Close only the master of a second isolated PTY.
        self.c.disconnect_port()
        master,slave=os.openpty()
        try:
            self.c.connect_port(os.ttyname(slave),115200)
        finally:
            os.close(slave)
            os.close(master)
        QTest.qWait(60)
        if self.c.port:
            self.c.last-=6
            self.c.tick()
        self.assertIsNone(self.c.port)
        self.assertFalse(self.w.start_btn.isEnabled())

    def test_busy_controller(self):
        self.tell('<Run|MPos:12,13,14|FS:500,0>')
        self.assertFalse(self.w.open_btn.isEnabled())
        self.assertFalse(self.c.ready)
        self.assertFalse(self.w.submit('УП',['M3']))
        self.w.jog_down((1,0,0))
        self.assertFalse(self.c.pending)
        self.assertTrue(self.w.sample)
        self.w.load(PROGRAM,'busy.nc')
        self.assertTrue(self.w.sample)

    def test_overrides(self):
        from PyQt5.QtWidgets import QPushButton,QDialog
        self.w.overrides()
        dlg=self.w.findChild(QDialog)
        buttons=dlg.findChildren(QPushButton)
        codes=[0x92,0x94,0x90,0x93,0x91,0x9b,0x9d,0x99,0x9c,0x9a,0x97,0x96,0x95]
        self.assertEqual(len(buttons),len(codes)+1)
        for key,code in zip(buttons,codes):
            key.click()
            self.expect(bytes([code]))
        dlg.close()
