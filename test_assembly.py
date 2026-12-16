import json
import tempfile
import unittest
from pathlib import Path
from test_revisions import SAMPLE,kit,pack,unpack,application,QApplication,Window,Project
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
import bom
import storage

TABLE=('Designator\tValue\tFootprint\tManufacturer Part\tDNP\tTolerance\n'
       'R1,R2\t10k\t0805\tM1\t\t1%\nR3\t33\t0805\tM1\t\t1%\nR4\t33\t0805\tM1\tyes\t1%').encode('utf-16')


class AssemblyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=kit(self.root/'assembly.zip')
        files=unpack(self.path.read_bytes())
        files['BOM.csv']=TABLE
        files['components.json']=json.dumps([dict(ref='R'+str(i),include=i!=5,layer=1) for i in range(1,6)])
        self.path.write_bytes(pack(files))

    def test_tables(self):
        p=Project(self.path)
        parts=p.assembly_parts()
        self.assertEqual(parts['R2']['extra']['Tolerance'],'1%')
        self.assertEqual(bom.conflicts(parts),{'M1'})
        self.assertEqual({r for r,i in parts.items() if i['excluded']},{'R4','R5'})
        self.assertEqual(bom.group_key('R1',parts['R1']),bom.group_key('R2',parts['R2']))
        self.assertNotEqual(bom.group_key('R1',parts['R1']),bom.group_key('R3',parts['R3']))
        self.assertRaises(ValueError,bom.read_csv,b'Designator,Value\nC1,1\nC1,2')
        self.assertIn('C1',bom.read_csv('Обозначение;Номинал\nC1;1'.encode('cp1251')))
        self.assertEqual(len(Project(SAMPLE).assembly_parts()),56)

    def test_instances(self):
        p=Project(self.path)
        path=self.root/'assembly.pcbwork'
        p.job.update(mounted=['R1'],bom_override=bom.read_csv(TABLE))
        p.save(path)
        storage.start(Project(path),2)
        a=Project(path,run=1)
        self.assertEqual(a.job['mounted'],[])
        self.assertTrue(a.job['bom_override'])
        a.job['mounted']=['R2']
        a.save(path)
        self.assertEqual(Project(path,run=1).job['mounted'],['R2'])
        self.assertEqual(Project(path,run=2).job['mounted'],[])

    def test_interactive(self):
        w=Window(self.path)
        self.addCleanup(w.hide)
        w.show()
        self.app.processEvents()
        QTest.keyClick(w.board,Qt.Key_M)
        self.assertEqual(w.board.mode,'assembly')
        a=w.assembly
        a.select('R1')
        self.assertEqual(a.group,{'R1','R2'})
        QTest.keyClick(w.board,Qt.Key_Space)
        self.assertEqual(a.ref,'R2')
        self.assertEqual(a.done,{'R1'})
        w.history(False)
        self.assertFalse(a.done)
        w.history(True)
        self.assertEqual(a.done,{'R1'})
        a.search.setText('R4')
        a.mark()
        self.assertEqual(a.done,{'R1'})
        a.search.clear()
        a.filter.setCurrentIndex(1)
        self.assertEqual(a.groups.count(),2)
        a.filter.setCurrentIndex(0)
        model=w.project.connectivity
        pos=w.board.matrix().map(model.paths[model.refs['R3'][0]].boundingRect().center())
        QTest.mouseClick(w.board,Qt.LeftButton,pos=pos.toPoint())
        self.assertEqual(a.ref,'R3')

    def test_batch(self):
        w=Window(self.path)
        self.addCleanup(w.hide)
        w.show()
        self.app.processEvents()
        w.set_mode('assembly')
        a=w.assembly
        a.filter.setCurrentIndex(1)
        a.choose_group(a.groups.item(0))
        QTest.keyClick(w.board,Qt.Key_Space,Qt.ShiftModifier)
        self.assertEqual(a.done,{'R1','R2'})
        self.assertEqual(a.ref,'R3')
        w.history(False)
        self.assertEqual(a.done,set())
        a.select('R1')
        a.mark()
        a.batch.click()
        self.assertEqual(a.done,{'R1','R2'})
        w.history(False)
        self.assertEqual(a.done,{'R1'})
        w.history(True)
        self.assertEqual(a.done,{'R1','R2'})

    def test_batch_scope(self):
        w=Window(self.path)
        self.addCleanup(w.hide)
        w.set_mode('assembly')
        a=w.assembly
        a.search.setText('R1')
        a.mark_group()
        self.assertEqual(a.done,{'R1'})
        a.search.clear()
        w.project.raw_parts['R2']['layer']=2
        a.load()
        a.refresh()
        a.select('R1')
        self.assertEqual(a.group,{'R1'})
        a.mark_group()
        self.assertEqual(a.done,{'R1'})

    def test_ratings(self):
        item={'Value':'100nF','Footprint':'0603','Voltage Rating':'16V','Tolerance':'5%'}
        for key,value in [('Voltage Rating','50V'),('Tolerance','10%'),('Footprint','0805')]:
            self.assertNotEqual(bom.group_key('C1',bom.part({},item)),
                                bom.group_key('C2',bom.part({},{**item,key:value})))
