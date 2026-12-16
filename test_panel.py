import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from test_cam import SAMPLE,application,Window,Project,QApplication,Export,Fabrication,pdf
from PyQt5.QtCore import QPointF
from PyQt5.QtGui import QPainterPath
from panel import build_panel,fit,Panel
from drawing import dxf
import storage
import cam

GRID=dict(width=150,height=100,cols=2,rows=2,turn=0,gap=2,margin=2)


class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.w=Window(SAMPLE)
        self.p=self.w.project
        self.layers=self.w.board.layers

    def tearDown(self):
        self.w.dirty=False
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_grid(self):
        p=self.p
        box=cam.outline(self.layers).boundingRect()
        self.assertEqual(fit(box,GRID),(4,0,2,2))
        self.assertEqual(fit(box,dict(GRID,width=100,height=150)),(4,1,2,2))
        with self.assertRaises(ValueError):build_panel(p,self.layers,dict(GRID,height=95))
        q,layers=build_panel(p,self.layers,GRID)
        self.assertEqual(q.bounds,(4,3,146,97))
        self.assertEqual(q.zero,(0,0))
        self.assertEqual(len(q.holes),4*len(p.holes))
        self.assertEqual(len(q.tiles),4)
        self.assertEqual(cam.stock(q).left(),0)
        self.assertEqual(cam.stock(q).top(),0)
        for k,items in p.groups().items():self.assertEqual(len(q.groups()[k]),4*len(items))
        self.assertEqual(len(cam.mill_paths(q,layers,.4,True,True)),20)
        with self.assertRaises(ValueError):cam.mill_paths(q,layers,2.1,False,True)
        self.assertEqual(p.stock,(100,50))
        self.assertEqual(p.name,'Practice')
        self.assertFalse(hasattr(p,'tiles'))

    def test_rotation(self):
        p=self.p
        p.origin=next(i for i,h in enumerate(p.holes) if not h.end)
        q,layers=build_panel(p,self.layers,dict(GRID,width=100,height=150,turn=1))
        x,y=p.zero
        self.assertAlmostEqual(q.zero[0],3-y)
        self.assertAlmostEqual(q.zero[1],4+x)
        self.assertEqual(q.local(q.holes[p.origin+len(p.holes)].center),(48,0))
        self.assertEqual(q.local(q.holes[p.origin+2*len(p.holes)].center),(0,72))
        for old,new in zip(p.holes,q.holes):
            if old.end:self.assertEqual(new.end,(round(3-old.end[1],7),round(4+old.end[0],7)))
        self.assertEqual(dxf(q).count(b'OUTLINE')-1,4*(dxf(p).count(b'OUTLINE')-1))
        self.assertEqual(cam.outline(layers).boundingRect(),cam.QRectF(3,4,94,142))
        self.assertIn(b'X-',cam.laser(q,[((q.zero[0]+1,q.zero[1]),(q.zero[0]+2,q.zero[1]))],'B',80,3,10))

    def test_dialog(self):
        d=Panel(self.w)
        d.fields['width'].setValue(150)
        d.fields['height'].setValue(100)
        d.autofit()
        d.show()
        self.app.processEvents()
        self.assertEqual(len(d.project.tiles),4)
        f=Fabrication(d)
        f.fields[0]['side'].setCurrentIndex(1)
        f.refresh()
        self.assertTrue(pdf(f.paper,f.canvas.paint).startswith(b'%PDF'))
        f.mode.setCurrentIndex(2)
        f.fields[2]['source'].setCurrentIndex(1)
        f.place(QPointF(2,2))
        self.assertEqual(d.project.job['refs'],[[2,2,None]])
        self.assertEqual(self.p.job['refs'],[])
        f.reject()
        x=Export(d)
        self.assertTrue(x.data.startswith(b'M48'))
        x.reject()
        d.remember()
        with tempfile.TemporaryDirectory() as tmp:
            dst=Path(tmp)/'panel.pcbwork'
            self.p.save(dst)
            self.assertEqual(Project(dst).job['panel'],d.state())
        d.fields['gap'].setValue(2.5)
        d.refresh()
        self.assertFalse(d.project.job['refs'])
        d.fields['width'].setValue(100)
        d.refresh()
        self.assertFalse(any(b.isEnabled() for b in d.actions))
        d.reject()

    def test_numbering(self):
        self.p.job['marks']=[['T',20,-15,'PCB-{id}',1.2]]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'panel.pcbwork'
            self.p.save(path)
            self.assertEqual(storage.start(self.p,4),1)
            # Check the labels and their placement without rendering each glyph twice.
            labels=[]
            render=cam.mark_path
            def record(job,mark):
                path=render(job,mark)
                labels.append((cam.marking(job,mark[3]),path))
                return path

            with patch.object(cam,'mark_path',side_effect=record):
                q,layers=build_panel(Project(path,run=1),self.layers,GRID)
            self.assertEqual([text for text,_ in labels],
                             ['PCB-0001','PCB-0002','PCB-0003','PCB-0004'])
            stride=len(self.layers['GTO'])+1
            self.assertEqual(len(layers['GTO']),4*stride)
            for index,(_,outline) in enumerate(labels):
                actual=layers['GTO'][(index+1)*stride-1][0]
                expected=q.transforms[index].map(outline)
                self.assertFalse(actual.isEmpty())
                self.assertEqual(actual.elementCount(),expected.elementCount())
                for i in range(expected.elementCount()):
                    a,b=actual.elementAt(i),expected.elementAt(i)
                    self.assertEqual(a.type,b.type)
                    self.assertAlmostEqual(a.x,b.x,places=6)
                    self.assertAlmostEqual(a.y,b.y,places=6)
            with self.assertRaises(ValueError):build_panel(Project(path,run=2),self.layers,GRID)
            self.assertEqual(Project(path).next_number,5)

    def test_silk(self):
        f=Fabrication(self.w,4)
        f.fields[4]['side'].setCurrentIndex(1)
        f.open_silk()
        self.assertEqual(f.fields[5]['side'].currentIndex(),1)
        self.assertFalse(f.savebtn.isEnabled())
        self.p.job['marks']=[['B',25,-23,'PCB',2]]
        for k,x in [('feed',200),('max',1000),('power',80)]:f.fields[5][k].setValue(x)
        f.refresh()
        self.assertTrue(f.savebtn.isEnabled(),f.info.text())
        self.assertIn('laser-silk-B-print',f.filename)
        self.assertIn(b'G0 X-',f.data)
        self.assertIn(b'M4 S0',f.data)
        self.assertNotIn(b'G1 Z',f.data)
        self.assertTrue(f.data.endswith(b'M5\nM2\n'))
        f.remember()
        self.assertEqual(self.p.job['cam']['5']['power'],80)
        self.assertEqual(f.fields[1]['power'].value(),0)
        f.reject()

    def test_protect(self):
        def rect(x,w):
            path=QPainterPath()
            path.addRect(x,0,w,5)
            return [(path,0,True,False)]
        layers={'GKO':rect(0,20),'GTO':rect(1,9),'GTS':rect(3,2)+rect(13,2)}
        self.p.holes=[]
        for inverse,want in [(False,[(1,3),(5,10)]),(True,[(0,1),(10,13),(15,20)])]:
            lines=cam.scan(self.p,layers,'T','O',1,inverse,True)
            self.assertEqual([(a[0],b[0]) for a,b in lines if a[1]==.5],want)
