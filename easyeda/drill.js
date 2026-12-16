const number = n => Number(n.toFixed(5))
const coord = ({x,y}) => 'X'+x.toFixed(5)+'Y'+y.toFixed(5)

export function chain({start, end, diameter}) {
  if (!end) return [start]
  const dx = end.x-start.x, dy = end.y-start.y
  const steps = Math.ceil(Math.hypot(dx,dy)/(diameter*0.5)-1e-10)
  if (!steps || steps>10000) throw Error('Некорректная длина паза')
  return Array.from({length:steps+1}, (_,i)=>({
    x:number(start.x+dx*i/steps), y:number(start.y+dy*i/steps)
  }))
}

export function excellon(holes, expand) {
  const tools = [...new Set(holes.map(h=>h.diameter))].sort((a,b)=>a-b)
  const tool = i => 'T'+String(i+1).padStart(2,'0')
  const lines = ['M48','METRIC,TZ',...tools.map((d,i)=>tool(i)+'C'+d.toFixed(5)),'%','G90','G05']
  tools.forEach((diameter,i)=>{
    lines.push(tool(i))
    const seen = new Set()
    for (const hole of holes) {
      if (hole.diameter!==diameter) continue
      if (hole.end && !expand) {
        lines.push(coord(hole.start)+'G85'+coord(hole.end),'G05')
      } else {
        for (const point of chain(hole)) {
          const key = coord(point)
          if (!seen.has(key)) lines.push(key)
          seen.add(key)
        }
      }
    }
  })
  return [...lines,'M30',''].join('\r\n')
}

// EasyEDA Pro uses absolute metric coordinates. Reject other dialects explicitly.
export function parseDrill(text, source) {
  const holes = [], tools = new Map()
  const type = /^;\s*TYPE\s*=\s*(\w+)/im.exec(text)?.[1].toUpperCase()
  const nonPlated = type ? type==='NON_PLATED' : /(?:^|[^a-z])NPTH(?:[^a-z]|$)/i.test(source)
  let diameter, metric = false, route, cutting = false
  const fail = line => { throw Error(source+' — неизвестная команда сверловки '+line) }
  for (let line of text.toUpperCase().split(/\r?\n/)) {
    line = line.split(';')[0].replace(/\s/g,'')
    if (!line || /^(M48|M95|M30|%|G90|G05|FMAT,2|T0+)$/.test(line)) continue
    if (/^(METRIC(,.*)?|M71)$/.test(line)) { metric = true; continue }
    const tool = /^T(\d+)(?:C([\d.]+))?$/.exec(line)
    if (tool) {
      if (tool[2]) tools.set(+tool[1],+tool[2])
      diameter = tools.get(+tool[1])
      continue
    }
    if (line==='M15') {cutting=true;continue}
    if (line==='M16') {cutting=false;route=undefined;continue}
    if (!metric || !(diameter>0)) fail(line)
    const point = s => {
      const match = /^X([+-]?\d*\.\d*)Y([+-]?\d*\.\d*)$/.exec(s)
      if (!match || !isFinite(+match[1]) || !isFinite(+match[2])) fail(line)
      return {x:+match[1],y:+match[2]}
    }
    if (/^G00X/.test(line)) {route=point(line.slice(3));continue}
    if (cutting && route && /^G01X/.test(line)) {
      const end=point(line.slice(3))
      holes.push({diameter,start:route,end,source})
      route=end
      continue
    }
    const [a,b,extra]=line.split('G85')
    if (extra!==undefined || cutting) fail(line)
    holes.push({diameter,start:point(a),end:b===undefined?undefined:point(b),source})
  }
  if (nonPlated) for (const hole of holes) hole.plated=false
  return holes
}

// Group by total spread, never by distance to just the previous diameter.
export function mergeTools(holes) {
  const sizes=[...new Set(holes.map(h=>h.diameter))].sort((a,b)=>a-b)
  const tools=new Map()
  for (let i=0;i<sizes.length;) {
    let j=i
    while (j+1<sizes.length && number(sizes[j+1]-sizes[i])<=0.02) j++
    const max=sizes[j], nominal=Number(max.toFixed(2))
    const target=nominal>0 && number(Math.abs(nominal-max))<=0.001 ? nominal : max
    for (;i<=j;i++) tools.set(sizes[i],target)
  }
  return holes.map(h=>({...h,originalDiameter:h.diameter,diameter:tools.get(h.diameter)}))
}
