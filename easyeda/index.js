import {unzipSync,zipSync,strFromU8,strToU8} from 'fflate'
import {readLayer,outline} from './gerber.js'
import {excellon,parseDrill,chain,mergeTools} from './drill.js'
import {openVias} from './mask.js'
import {sheet} from './print.js'

function sameHole(a,b) {
  const close=(p,q)=>Math.hypot(p.x-q.x,p.y-q.y)<0.001
  if (Math.abs(a.diameter-b.diameter)>0.001 || !!a.end!==!!b.end) return false
  return (close(a.start,b.start) && (!a.end || close(a.end,b.end))) ||
    (a.end && close(a.start,b.end) && close(a.end,b.start))
}

export async function makeKit(bytes,pcb,components,bom) {
  const files=Object.entries(unzipSync(bytes))
  const cam=Object.fromEntries(files)
  const entry=ext=>{
    const found=files.filter(([name])=>name.toUpperCase().endsWith('.'+ext))
    if (found.length!==1) throw Error('Проверьте слой '+ext+' в Gerber')
    return found[0]
  }
  const layer=ext=>readLayer(strFromU8(entry(ext)[1]))
  const board=layer('GKO')
  const {slots,...box}=outline(board)
  const contour=board.filter(s=>s.kind==='trace')
  const holes=[], viaDrills=[]
  for (const [name,data] of files) {
    if (!/\.(drl|xln)$/i.test(name)) continue
    const text=strFromU8(data)
    const via=/Through_Via\./i.test(name) || /^;Layer:\s*PTH_Through_Via\s*$/im.test(text)
    for (const hole of parseDrill(text,name)) {
      if (via) viaDrills.push(hole)
      if (!holes.some(h=>sameHole(h,hole))) holes.push(hole)
    }
  }
  for (const slot of slots) if (!holes.some(h=>sameHole(h,slot))) holes.push(slot)
  if (!holes.length) throw Error('Нет данных сверловки в Gerber')
  const drills=mergeTools(holes)
  const metadata={version:2,unit:'mm',view:'top',bounds:box,holes:drills.map(h=>
    h.end?{...h,kind:'slot',points:chain(h)}:{...h,kind:'round'})}
  const top={shapes:layer('GTL'),mirror:true}
  const bottom={shapes:layer('GBL'),mirror:false}
  const mask=(ext,side)=>{
    const [name,data]=entry(ext)
    const opened=openVias(strFromU8(data),side.shapes,viaDrills)
    cam[name]=strToU8(opened)
    return {shapes:readLayer(opened),mirror:side.mirror}
  }
  const front=mask('GTS',top), back=mask('GBS',bottom)
  const manifest={}
  if (pcb) {
    if (!pcb.uuid || !pcb.parentProjectUuid) throw Error('Нет UUID платы или проекта')
    manifest['manifest.json']=strToU8(JSON.stringify({format:'pcb-workshop',version:1,
      source:'EasyEDA Pro',projectUuid:pcb.parentProjectUuid,pcbUuid:pcb.uuid,
      boardName:pcb.name,exportedAt:new Date().toISOString(),units:'mm'},null,2))
  }
  return zipSync({
    ...manifest,
    ...(bom?.length ? {'BOM.csv':bom} : {}),
    ...(components ? {'components.json':strToU8(JSON.stringify(components))} : {}),
    '00-Both-landscape.pdf':await sheet([top,bottom],box,holes,contour),
    '01-Top-mirrored.pdf':await sheet([top],box,holes,contour),
    '02-Bottom-direct.pdf':await sheet([bottom],box,holes,contour),
    '03-Drill-chain.drl':strToU8(excellon(drills,true)),
    '04-Original-G85.drl':strToU8(excellon(drills,false)),
    '05-UV-Both-landscape.pdf':await sheet([front,back],box,[],[]),
    '06-UV-Top-mirrored.pdf':await sheet([front],box,[],[]),
    '07-UV-Bottom-direct.pdf':await sheet([back],box,[],[]),
    'Gerber-CAM-open-vias.zip':zipSync(cam),
    'Gerber-EasyEDA-original.zip':bytes,
    'holes.json':strToU8(JSON.stringify(metadata,null,2))
  })
}

export function describePart(part) {
  const properties=part.getState_OtherProperty?.() || {}
  return {
    ref:part.getState_Designator(),id:part.getState_UniqueId?.() || part.getState_PrimitiveId(),
    name:part.getState_Name?.(),value:properties.Value ?? properties.value ?? properties['参数值'],
    footprint:part.getState_Footprint?.()?.name,device:part.getState_Component?.()?.name,
    manufacturer:part.getState_Manufacturer?.(),mpn:part.getState_ManufacturerId?.(),
    supplier:part.getState_Supplier?.(),sku:part.getState_SupplierId?.(),
    include:part.getState_AddIntoBom?.(),properties,
    x:part.getState_X(),y:part.getState_Y(),rotation:part.getState_Rotation(),layer:part.getState_Layer()
  }
}

let busy=false
export async function exportLut() {
  if (busy) return
  busy=true
  try {
    const pcb=await eda.dmt_Pcb.getCurrentPcbInfo()
    if (!pcb) throw Error('Откройте плату в редакторе PCB')
    eda.sys_Message.showToastMessage('ЛУТ · Подготовка слоёв и сверловки…')
    const file=await eda.pcb_ManufactureData.getGerberFile('lut')
    if (!file) throw Error('EasyEDA не сформировала Gerber')
    let components
    if (eda.pcb_PrimitiveComponent?.getAll) {
      const parts=await eda.pcb_PrimitiveComponent.getAll()
      components=parts.map(describePart).filter(item=>item.ref)
    }
    let bom
    try {
      const fileBom=await eda.pcb_ManufactureData.getBomFile('PCB_Workshop','csv')
      if (fileBom) bom=new Uint8Array(await fileBom.arrayBuffer())
    } catch (error) {
      console.warn('PCB Workshop: BOM',error)
    }
    if (!bom?.length) eda.sys_Message.showToastMessage('BOM.csv недоступен. Сохраняю доступные свойства компонентов.')
    const current=await eda.dmt_Pcb.getCurrentPcbInfo()
    if (current?.uuid!==pcb.uuid || current?.parentProjectUuid!==pcb.parentProjectUuid)
      throw Error('Активная плата изменилась во время экспорта. Повторите экспорт.')
    const bytes=await makeKit(new Uint8Array(await file.arrayBuffer()),pcb,components,bom)
    const name=pcb.name.replace(/[^\p{L}\p{N}_.-]+/gu,'_')+'-LUT.zip'
    await eda.sys_FileSystem.saveFile(new File([bytes],name,{type:'application/zip'}),name)
  } catch (e) {
    eda.sys_Dialog.showInformationMessage(String(e.message??e),'ЛУТ · Ошибка экспорта')
  } finally {busy=false}
}
