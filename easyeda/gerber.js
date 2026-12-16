// Metric RS-274X subset emitted by EasyEDA Pro. Preserve arcs for slot detection.
const roundRectMacro='%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%'

export function readLayer(text) {
  const aperture = new Map(), shapes = []
  let current, path, region, clear = false, via=false, roundRect=false
  if (!text.includes('%MOMM*%') || !text.includes('%FSLAX45Y45*%'))
    throw Error('Ожидался Gerber в мм с форматом 4.5')
  for (const raw of text.split(/\r?\n/)) {
    const s = raw.trim()
    if (s==='G04 Via Start*' || s==='G04 Via End*') via=s==='G04 Via Start*'
    if (s===roundRectMacro) {roundRect=true;continue}
    const rr=/^%ADD(\d+)RoundRect,([^*]+)\*%$/.exec(s)
    if (rr && roundRect) {
      const values=rr[2].split('X').map(Number)
      if (values.length!==5 || !values.every(Number.isFinite) || values[0]<=0)
        throw Error('Некорректная апертура RoundRect')
      const [width,x,y,u,v]=values
      aperture.set(rr[1],{type:'RoundRect',width,corners:[[x,y],[u,v],[-x,-y],[-u,-v]]})
      continue
    }
    if (!s || /^(G04|%FSLAX45Y45|%MOMM|G75\*|M02\*)/.test(s)) continue
    const add = /^%ADD(\d+)([COR]),([\d.]+)(?:X([\d.]+))?\*%$/.exec(s)
    if (add) {
      aperture.set(add[1], {type:add[2],w:+add[3],h:+(add[4]??add[3])})
      continue
    }
    const select = /^(?:G54)?D(\d+)\*$/.exec(s)
    if (select && aperture.has(select[1])) {current=aperture.get(select[1]);continue}
    if (s==='%LPC*%' || s==='%LPD*%') {clear=s==='%LPC*%';continue}
    if (s==='G36*') {
      region={kind:'fill',paths:[],clear}
      shapes.push(region)
      continue
    }
    if (s==='G37*') {region=path=undefined;continue}
    const m=/^(?:G0([123]))?X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*$/.exec(s)
    if (!m) throw Error('Неподдерживаемая команда Gerber '+s.slice(0,75))
    const p={x:m[2]/1e5,y:m[3]/1e5}
    if (m[6]==='3' && current) {
      shapes.push({kind:'pad',p,...current,clear,via})
    } else if (m[6]==='2') {
      path=[p]
      if (region) region.paths.push(path)
      else if (current?.type==='C') shapes.push({kind:'trace',paths:[path],width:current.w,clear})
      else throw Error('Неизвестная апертура линии')
    } else if (m[6]==='1' && path) {
      if (+m[1]>1) {
        const a=path.at(-1), i=m[4]/1e5, j=m[5]/1e5
        const x=a.x+i,y=a.y+j,r=Math.hypot(i,j)
        if (!r) throw Error('Дуга без радиуса')
        const start=Math.atan2(-j,-i)
        let sweep=Math.atan2(p.y-y,p.x-x)-start
        if (m[1]==='2' && sweep>=0) sweep-=2*Math.PI
        if (m[1]==='3' && sweep<=0) sweep+=2*Math.PI
        p.arc={x,y,r,start,sweep}
      }
      path.push(p)
    } else throw Error('Нарушена последовательность Gerber')
  }
  if (region || !text.includes('M02*')) throw Error('Незавершённый Gerber')
  return shapes
}

export function* points(path) {
  for (const p of path) {
    if (p.arc) {
      const {x,y,r,start,sweep}=p.arc
      // Max chord error 0.001 mm.
      const count=Math.ceil(Math.abs(sweep)/Math.min(0.25,Math.sqrt(0.008/r)))
      for (let k=1;k<count;k++) {
        const t=start+sweep*k/count
        yield {x:x+r*Math.cos(t),y:y+r*Math.sin(t)}
      }
    }
    yield p
  }
}

export function outline(shapes) {
  const paths=shapes.flatMap(s=>s.paths??[])
  const all=paths.flatMap(p=>[...points(p)])
  if (!all.length) throw Error('Нет контура платы')
  const xs=all.map(p=>p.x),ys=all.map(p=>p.y)
  const left=Math.min(...xs),bottom=Math.min(...ys)
  const right=Math.max(...xs),top=Math.max(...ys)
  const slots=[]
  for (const path of paths) {
    const arcs=path.filter(p=>p.arc).map(p=>p.arc)
    if (arcs.length!==2 || path.length!==5 || arcs.some(a=>Math.abs(Math.abs(a.sweep)-Math.PI)>0.001)) continue
    const [a,b]=arcs
    if (Math.abs(a.r-b.r)>0.001 || a.sweep*b.sweep<0 || Math.hypot(path[0].x-path[4].x,path[0].y-path[4].y)>0.001) continue
    if ([a,b].some(c=>c.x-c.r<=left+0.001 || c.x+c.r>=right-0.001 || c.y-c.r<=bottom+0.001 || c.y+c.r>=top-0.001)) continue
    slots.push({start:{x:a.x,y:a.y},end:{x:b.x,y:b.y},diameter:+(2*a.r).toFixed(5),source:'GKO'})
  }
  return {left,right,top,bottom,slots}
}
