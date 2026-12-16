import {inflateSync} from 'node:zlib'
import test from 'node:test'
import assert from 'node:assert/strict'
import {strToU8,strFromU8,zipSync,unzipSync} from 'fflate'
import {PDFDocument} from 'pdf-lib'
import {parseDrill,chain,excellon,mergeTools} from './drill.js'
import {makeKit,describePart} from './index.js'

const drill='M48\nMETRIC,LZ,0000.00000\nT01C0.60000\n%\nG05\nG90\nT01\nX1.0Y-3.0\nX1.0Y-2.0G85X1.6Y-1.2\nM30'
test('G85, наклонный паз и обратное чтение Excellon',()=>{
  const holes=parseDrill(drill,'test')
  assert.equal(holes.length,2)
  assert.deepEqual(parseDrill(excellon(holes,false),'test'),holes)
  const pts=chain(holes[1])
  assert.equal(pts.length,5)
  assert.deepEqual(pts.at(-1),holes[1].end)
  assert.deepEqual(pts[2],{x:1.3,y:-1.6})
  assert.equal(parseDrill(excellon(holes,true),'test').length,6)
  assert.throws(()=>parseDrill(drill.replace('METRIC','INCH'),'bad'))
})

const layer=s=>strToU8('%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.25*%\nG75*\nG54D10*\n'+s+'\nM02*')
const outline=`G01X2540000Y-254000D02*
G01X2794000Y-254000D01*
G02X2794000Y-381000I0J-63500D01*
G01X2540000Y-381000D01*
G02X2540000Y-254000I0J63500D01*
G01X0Y-4600000D02*
G01X0Y0D01*
G01X7000000Y0D01*
G01X7000000Y-4600000D01*
G01X0Y-4600000D01*`
test('Овал GKO, повторные Via, размер страниц и число сверлений',async()=>{
  const files=unzipSync(await makeKit(zipSync({
    'top.GTL':layer('G01X100000Y-300000D03*'),
    'bottom.GBL':layer('G01X300000Y-500000D03*'),
    'mask.GTS':layer(''),'mask.GBS':layer(''),
    'board.GKO':layer(outline),
    'through.DRL':strToU8(drill),'via.DRL':strToU8(drill)
  }),{name:'Плата',uuid:'board',parentProjectUuid:'project'},[],new Uint8Array([255,254,1,0])))
  assert.deepEqual([...files['BOM.csv']],[255,254,1,0])
  const meta=JSON.parse(strFromU8(files['manifest.json']))
  assert.equal(meta.projectUuid,'project')
  assert.equal(meta.pcbUuid,'board')
  assert.equal(meta.format,'pcb-workshop')
  const data=JSON.parse(strFromU8(files['holes.json']))
  assert.equal(data.holes.length,3)
  assert.equal(data.holes[2].diameter,1.27)
  assert.equal(data.holes[2].points.length,5)
  assert.equal(parseDrill(strFromU8(files['03-Drill-chain.drl']),'out').length,11)
  const pair=await PDFDocument.load(files['00-Both-landscape.pdf'])
  assert.equal(pair.getPageCount(),1)
  const page=pair.getPage(0)
  assert.deepEqual([page.getWidth(),page.getHeight()].map(n=>Math.round(n*25.4/72)),[297,210])
  const ops=inflateSync(page.node.Contents().lookup(0).contents).toString()
  assert.doesNotMatch(ops,/\b(BT|Tj|TJ)\b/)
  assert.deepEqual(ops.split('\n').filter(s=>s.includes(' 0 0 1 ') && s.endsWith(' cm')),[
    '-1 0 0 1 133.50000 128.00000 cm',
    '1 0 0 1 163.50000 128.00000 cm'
  ])
  assert.ok(ops.includes('48.50000 80.00000 200.00000 50.00000 re S'))
  assert.equal(ops.split('148.50000 80.00000 m 148.50000 130.00000 l S').length-1,1)
  assert.equal(ops.match(/0\.12000 w/g).length,16)
  for(const name of ['01-Top-mirrored.pdf','02-Bottom-direct.pdf']){
    const pdf=await PDFDocument.load(files[name])
    assert.equal(pdf.getPageCount(),1)
    const stream=pdf.getPage(0).node.Contents().lookup(0)
    const ops=inflateSync(stream.contents).toString()
    assert.ok(!ops.includes(' re S'))
    assert.doesNotMatch(ops,/\b(BT|Tj|TJ)\b|0\.13000 w/)
    assert.match(ops,/0\.00000 -46\.00000 m.*70\.00000 0\.00000 l.*0\.10000 w S/s)
    for (const x of [60,150]) for (const y of [128.5,168.5]) {
      assert.ok(ops.includes((x-2).toFixed(5)+' '+y.toFixed(5)+' m '+(x+2).toFixed(5)+' '+y.toFixed(5)+' l S'))
    }
    assert.equal(Math.round(pdf.getPage(0).getWidth()*25.4/72),210)
  }
})

test('Type-C Multi-Layer — обе метки NPTH на всех шаблонах без дублей в сверловке',async()=>{
  const npth=';TYPE=NON_PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C0.64999\n%\nG05\nG90\nT01\nX5.09803Y-16.73301\nX5.09803Y-10.95299\nM30'
  const holes=parseDrill(npth,'mechanical.DRL')
  assert.deepEqual(holes,parseDrill(npth.split('\n').slice(1).join('\n'),'mechanical.DRL').map(h=>({...h,plated:false})))
  assert.equal(parseDrill(drill,'Drill_NPTH_Through.DRL')[0].plated,false)
  const files=unzipSync(await makeKit(zipSync({
    'top.GTL':layer('G01X100000Y-300000D03*'),
    'bottom.GBL':layer('G01X300000Y-500000D03*'),
    'mask.GTS':layer(''),'mask.GBS':layer(''),
    'board.GKO':layer(outline),'mechanical.DRL':strToU8(npth)
  })))
  assert.equal(JSON.parse(strFromU8(files['holes.json'])).holes.filter(h=>h.plated===false).length,2)
  for(const [name,data] of Object.entries(files)){
    if(name.endsWith('.drl')){
      const round=parseDrill(strFromU8(data),name).filter(h=>h.diameter===0.65)
      assert.deepEqual(round.map(h=>h.start),holes.map(h=>h.start))
    }
    if(!name.endsWith('.pdf') || name.includes('-UV-')) continue
    const pdf=await PDFDocument.load(data)
    const ops=inflateSync(pdf.getPage(0).node.Contents().lookup(0).contents).toString()
    for(const y of ['-16.73301','-10.95299']){
      const segment='5.09803 '+y+' m 5.09803 '+y+' l S'
      const mark='0 G\n0.50000 w '+segment+'\n1 G\n0.20000 w '+segment
      assert.equal(ops.split(mark).length-1,name.startsWith('00')?2:1)
    }
  }
})

test('Диаметры группируются по разбросу до 0,02 мм без цепного объединения',()=>{
  const sizes=[0.50012,0.5,1.08204,1.10002,0.65,0.67,0.68]
  const tools=mergeTools(sizes.map(diameter=>({diameter})))
  assert.deepEqual(tools.map(h=>h.diameter),[0.5,0.5,1.1,1.1,0.67,0.67,0.68])
  assert.deepEqual(tools.map(h=>h.originalDiameter),sizes)
})

test('УФ и CAM открывают Via по диаметру меди, исходный ZIP остаётся целым',async()=>{
  const copper=layer('G04 Via Start*\nG01X100000Y-300000D03*\nG04 Via End*')
  const mask=layer('G01X300000Y-500000D03*')
  const source=zipSync({
    'c.GTL':copper,'c.GBL':copper,'c.GKO':layer(outline),
    'c.GTS':mask,'c.GBS':mask,'other.GTO':strToU8('silk'),
    'Drill_PTH_Through_Via.DRL':strToU8('M48\nMETRIC,LZ\nT01C0.1\n%\nT01\nX1.0Y-3.0\nM30')
  })
  const kit=unzipSync(await makeKit(source))
  assert.deepEqual(kit['Gerber-EasyEDA-original.zip'],source)
  const cam=unzipSync(kit['Gerber-CAM-open-vias.zip'])
  for(const [name,data] of Object.entries(unzipSync(source))){
    if(!/\.G[TB]S$/.test(name)) assert.deepEqual(cam[name],data)
    else {
      const text=strFromU8(cam[name])
      assert.ok(text.includes('%ADD11C,0.35000*%'))
      assert.equal(text.split('G01X100000Y-300000D03*').length-1,1)
    }
  }
  for(const name of ['05-UV-Both-landscape.pdf','06-UV-Top-mirrored.pdf','07-UV-Bottom-direct.pdf']){
    const pdf=await PDFDocument.load(kit[name])
    const ops=inflateSync(pdf.getPage(0).node.Contents().lookup(0).contents).toString()
    assert.equal(ops.split('0.35000 w 1.00000 -3.00000 m').length-1,name.startsWith('05')?2:1)
    assert.ok(!ops.includes('0.06500 w'))
    assert.ok(!ops.includes('70.00000 -46.00000 l'))
  }
})

test('Свойства компонентов для монтажа сохраняются и для исключённых из BOM',()=>{
  const data={Designator:'R1',UniqueId:'id',OtherProperty:{Value:'330',Tolerance:'1%'},
    Footprint:{name:'R0603'},ManufacturerId:'m1',SupplierId:'s1',AddIntoBom:false,X:3,Y:4,Rotation:90,Layer:2}
  const part=describePart(Object.fromEntries(Object.entries(data).map(([k,v])=>['getState_'+k,()=>v])))
  assert.deepEqual([part.ref,part.value,part.footprint,part.mpn,part.sku,part.include,part.properties.Tolerance,part.layer],
    ['R1','330','R0603','m1','s1',false,'1%',2])
})
