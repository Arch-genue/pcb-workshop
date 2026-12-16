// Dark flashes describe openings on EasyEDA's positive solder-mask layers.
// Append them after any clear operations so a tented via is always exposed.
export function openVias(text,copper,drills) {
  const pads=copper.filter(s=>s.kind==='pad' && !s.clear)
  const vias=new Set(pads.filter(p=>p.via))
  for (const {start} of drills) {
    const pad=pads.find(s=>s.type==='C' && Math.hypot(s.p.x-start.x,s.p.y-start.y)<0.001)
    if (!pad) throw Error('Нет медного кольца Via в точке '+start.x+', '+start.y)
    vias.add(pad)
  }
  if (!vias.size) return text
  const used=Array.from(text.matchAll(/%ADD(\d+)/g),m=>Number(m[1]))
  let next=Math.max(9,...used)+1
  const definitions=[], flashes=['G04 Open vias*','%LPD*%']
  const codes=new Map()
  for (const pad of vias) {
    if (pad.type!=='C') throw Error('Неизвестная форма Via')
    const diameter=(pad.w+0.10).toFixed(5)
    if (!codes.has(diameter)) {
      codes.set(diameter,next)
      definitions.push('%ADD'+next+++'C,'+diameter+'*%')
    }
    flashes.push('G54D'+codes.get(diameter)+'*',
      'G01X'+Math.round(pad.p.x*1e5)+'Y'+Math.round(pad.p.y*1e5)+'D03*')
  }
  if (!text.includes('%MOMM*%') || !/M02\*\s*$/.test(text)) throw Error('Некорректный Gerber маски')
  return text.replace('%MOMM*%',['%MOMM*%',...definitions].join('\n'))
    .replace(/M02\*\s*$/,[...flashes,'M02*',''].join('\n'))
}
