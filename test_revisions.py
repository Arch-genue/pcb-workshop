import os
import tempfile
import unittest
import json
import zipfile
import io
from pathlib import Path
from dataclasses import replace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
os.environ['XDG_CONFIG_HOME']=tempfile.mkdtemp()
from main import Window,application,QApplication
from project import Project,unpack
import storage,cam,comparison
from revisions import Manager,Diff,candidate

SAMPLE=Path(__file__).parent/'tests/Practice-LUT.zip'


def pack(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in files.items():z.writestr(name,value)
    return out.getvalue()


def kit(path,edit=False,uid='pcb',comment=False):
    files=unpack(SAMPLE.read_bytes())
    files['manifest.json']=json.dumps(dict(format='pcb-workshop',version=1,projectUuid='project',pcbUuid=uid))
    camkey='Gerber-CAM-open-vias.zip'
    layers=unpack(files[camkey])
    key=next(k for k in layers if k.endswith('GTL'))
    if edit:
        doc=json.loads(files['holes.json'])
        doc['holes'].pop(0)
        files['holes.json']=json.dumps(doc)
        layers[key]=layers[key].replace(b'M02*',b'G54D10*\nG01X2000000Y-1200000D02*\nG01X4500000Y-1800000D01*\nM02*')
    if comment:layers[key]=b'G04 export time*\n'+layers[key]
    files[camkey]=pack(layers)
    path.write_bytes(pack(files))
    return path


class Revisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or application()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.path=self.root/'Practice.pcbwork'
        self.p=Project(kit(self.root/'first.zip'))
        self.p.save(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_roundtrip(self):
        p=Project(self.path)
        self.assertEqual(p.data,self.p.data)
        self.assertEqual(p.identity,('project','pcb'))
        p.notes='заметка'
        p.save(self.path)
        self.assertRaises(ValueError,self.p.save,self.path)
        copy=self.root/'copy.pcbwork'
        p.save(copy)
        self.assertEqual(Project(copy).notes,'заметка')
        self.assertEqual(Project(self.path).notes,'заметка')

    def test_gerber_aperture_noise(self):
        def commands(code,diameter,spare):
            return list(comparison.layer_commands(
                f'%ADD{code}C,{diameter}*%\n%ADD19C,{spare}*%\nG54D19*\nG54D{code}*\nX100Y200D03*'))
        old=commands(15,'0.20','0.2047')
        self.assertEqual(old,commands(16,'0.2','0.3071'))
        self.assertNotEqual(old,commands(16,'0.201','0.3071'))
        self.assertEqual(old[-1],'X100Y200D03*')

    def test_legacy_diff_signature(self):
        with storage.database(self.path,True) as db:
            db.execute("UPDATE revisions SET signature='legacy-hash'")
        src=unpack(self.p.data)
        key='Gerber-CAM-open-vias.zip'
        layers=unpack(src[key])
        outline=next(k for k in layers if k.endswith('GKO'))
        layers[outline]=layers[outline].replace(b'M02*',b'%ADD987C,0.9003*%\nM02*')
        src[key]=pack(layers)
        update=self.root/'latest.zip'
        update.write_bytes(pack(src))
        new=candidate(self.p,update)
        self.assertEqual(comparison.features(self.p),comparison.features(new))
        w=Window(self.path)
        w.incoming.folder=self.root
        w.incoming.reset()
        w.incoming.scan()
        self.assertIsNone(w.incoming.pending)
        self.assertTrue(Diff(w,w.project,new,True).same)
        w.close()
        self.assertEqual(storage.accept(self.p,new),1)
        self.assertEqual(len(storage.history(self.p)[0]),1)

    def test_revision(self):
        p=self.p
        p.origin=0
        p.holes[1]=replace(p.holes[1],enabled=False)
        new=candidate(p,kit(self.root/'new.zip',True))
        self.assertNotEqual(comparison.signature(p),comparison.signature(new))
        issues=comparison.transfer(p,new,comparison.layers(new))
        self.assertTrue(any('Ноль' in msg for msg in issues))
        self.assertFalse(new.holes[0].enabled)
        self.assertEqual(storage.accept(p,new,'v2'),2)
        current=Project(self.path)
        self.assertFalse(current.holes[0].enabled)
        self.assertEqual(current.data,new.data)
        self.assertEqual(current.name,p.name)
        self.assertEqual(Project(self.path,revision=1).origin,0)
        storage.activate(current,1)
        self.assertEqual(Project(self.path).data,p.data)

    def test_duplicate_and_foreign(self):
        self.assertRaises(ValueError,candidate,self.p,kit(self.root/'other.zip',uid='different'))
        same=candidate(self.p,kit(self.root/'renamed.zip',comment=True))
        self.assertEqual(storage.accept(self.p,same),1)
        self.assertEqual(len(storage.history(self.p)[0]),1)

    def test_instances(self):
        p=self.p
        p.job['marks']=[['T',20,-15,'PCB-{id}',1.2]]
        p.done[0]=True
        p.job['cam']={'3':{'feed':15}}
        self.assertEqual(storage.start(p,2),1)
        a=Project(self.path,run=1)
        self.assertFalse(any(a.done))
        self.assertEqual(cam.marking(a.job,'PCB-{id} R{rev}'),'PCB-0001 R01')
        a.done[1]=True
        self.assertRaises(ValueError,storage.result,a,'Брак','')
        storage.result(a,'Ошибка','Обрыв')
        current=Project(self.path)
        self.assertEqual(current.next_number,3)
        new=candidate(current,kit(self.root/'changed.zip',True))
        comparison.transfer(current,new,comparison.layers(new))
        storage.accept(current,new)
        self.assertEqual(storage.start(Project(self.path)),3)
        self.assertEqual(Project(self.path,run=3).revision,2)
        self.assertEqual(Project(self.path,run=3).job['cam'],p.job['cam'])
        a=Project(self.path,run=1)
        self.assertEqual((a.revision,a.status,a.reason),(1,'Ошибка','Обрыв'))
        self.assertTrue(a.done[1])
        self.assertFalse(Project(self.path,run=2).done[1])

    def test_legacy(self):
        original=Project(SAMPLE)
        path=self.root/'legacy.pcbwork'
        original.job['serial']=8
        path.write_bytes(pack({'workshop.json':json.dumps(original.state()),'source':original.data}))
        old=path.read_bytes()
        p=Project(path)
        p.save(path)
        self.assertEqual(Path(str(path)+'.v1.bak').read_bytes(),old)
        self.assertEqual(Project(path).job['serial'],8)
        self.assertEqual(storage.start(p),1)
        self.assertEqual(Project(path,run=1).job['serial'],1)

    def test_draft_and_export(self):
        p=self.p
        p.notes='Черновик'
        storage.draft(p)
        original=Project(self.path)
        self.assertEqual(original.notes,'')
        r,u,data=storage.recovery(original)
        restored=Project(self.path,revision=r,run=u,draft=data)
        self.assertEqual(restored.notes,'Черновик')
        restored.save(self.path)
        self.assertIsNone(storage.recovery(restored))
        storage.log_export(restored,'test.nc',b'test')
        self.assertEqual(storage.exports(restored)[0][3],'test.nc')

    def test_components(self):
        other=Project(self.root/'first.zip')
        other.components={'R1':{'value':'10k','name':'R','x':0,'y':0,'rotation':0,'layer':1}}
        self.assertNotEqual(comparison.signature(self.p),comparison.signature(other))
        self.assertEqual(next(comparison.differences(self.p,other))[0],'PART')

    def test_binding(self):
        p=Project(SAMPLE)
        path=self.root/'old.pcbwork'
        p.save(path)
        self.assertEqual(storage.accept(p,self.p),1)
        self.assertEqual(Project(path).identity,('project','pcb'))

    def test_gui(self):
        w=Window(self.path)
        w.show()
        w.incoming.folder=self.root
        w.incoming.reset()
        w.incoming.scan()
        self.assertIsNone(w.incoming.pending)
        edited=kit(self.root/'update.zip',True)
        kit(self.root/'other.zip',uid='unrelated')
        w.incoming.scan()
        self.assertEqual(w.incoming.pending,edited)
        d=Manager(w)
        d.show()
        v=Diff(d,w.project,candidate(w.project,edited),True)
        v.show()
        for i in range(v.mode.count()):
            v.mode.setCurrentIndex(i)
            self.app.processEvents()
            self.assertFalse(v.grab().isNull())
        self.assertGreater(v.list.count(),0)
        v.list.setCurrentRow(0)
        v.grab()
        v.reject()
        d.reject()
        self.assertEqual(Project(self.path).current,1)
        w.close()
