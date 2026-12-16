import {PDFDocument} from 'pdf-lib'
import {points} from './gerber.js'

const pt = 72/25.4
const fmt = v => {
  if (!Number.isFinite(v)) throw Error('Некорректная геометрия PDF')
  return v.toFixed(5)
}
const xy = p => fmt(p.x)+' '+fmt(p.y)
const line = (a,b,w) => fmt(w)+' w '+xy(a)+' m '+xy(b)+' l S'
function draw(s) {
  const ink = s.clear?'1 g 1 G ':'0 g 0 G '
  if (s.kind==='pad') {
    const {p:{x,y},w,h}=s
    if (s.type==='RoundRect') {
      // The macro strokes the four sides of a filled polygon with round joins.
      const polygon=s.corners.map(([dx,dy],i)=>xy({x:x+dx,y:y+dy})+(i?' l':' m'))
      return ink+fmt(s.width)+' w '+polygon.join(' ')+' h B'
    }
    if (s.type==='R') return ink+[x-w/2,y-h/2,w,h].map(fmt).join(' ')+' re f'
    const dx=Math.max(0,(w-h)/2),dy=Math.max(0,(h-w)/2)
    return ink+line({x:x-dx,y:y-dy},{x:x+dx,y:y+dy},Math.min(w,h))
  }
  const commands=[ink]
  for (const path of s.paths) {
    let move=true
    for (const point of points(path)) {
      commands.push(xy(point)+(move?' m':' l'))
      move=false
    }
  }
  commands.push(s.kind==='fill'?'f*':fmt(s.width)+' w S')
  return commands.join('\n')
}

function template({shapes,mirror},box,holes,contour,cx,cy) {
  const {left,right,top,bottom}=box
  const w=right-left,h=top-bottom
  const x=cx-w/2,y=cy-h/2
  const commands=['q',pt+' 0 0 '+pt+' 0 0 cm','1 J 1 j']
  // Keep the entire cross in the offcut of a centred 100 × 50 mm blank.
  if (w<=100 && h<=50 && (w<=84 || h<=34)) {
    for (const X of [cx-45,cx+45]) for (const Y of [cy-20,cy+20]) {
      commands.push(line({x:X-2,y:Y},{x:X+2,y:Y},0.12),line({x:X,y:Y-2},{x:X,y:Y+2},0.12))
    }
  }
  commands.push((mirror?'-1':'1')+' 0 0 1 '+fmt(mirror?x+right:x-left)+' '+fmt(y-bottom)+' cm')
  for (const s of shapes) commands.push(draw(s))
  // Multi-Layer NPTHs have no copper pad to contrast with a white pilot.
  // Confine the toner mark to the material removed by drilling.
  for (const {start,end,diameter,plated} of holes) {
    if (plated===false) {
      const outer=Math.min(0.5,diameter*0.8)
      commands.push('0 G',line(start,end??start,outer),'1 G',line(start,end??start,outer*0.4))
    } else {
      commands.push('1 G',line(start,end??start,Math.min(0.3,diameter*0.65)))
    }
  }
  for (const s of contour) commands.push(draw({...s,width:0.1,clear:false}))
  commands.push('Q')
  return commands.join('\n')+'\n'
}

export async function sheet(sides,box,holes,contour) {
  const pdf=await PDFDocument.create()
  const w=box.right-box.left,h=box.top-box.bottom
  const pair=sides.length===2
  // Adjacent blanks share one cut. Keep full scale for oversized boards.
  const pitch=Math.max(100,w), blankHeight=Math.max(50,h)
  const landscape=pair || (w>180 && h<=180)
  const H=Math.max(landscape?210:297,h+48)
  const W=pair?Math.max(297,H*297/210,2*pitch+30):Math.max(landscape?297:210,w+30)
  const page=pdf.addPage([W*pt,H*pt])
  const commands=sides.map((side,i)=>{
    const cx=W/2+(i-(sides.length-1)/2)*pitch
    return template(side,box,holes,contour,cx,H/2)
  })
  if (pair) {
    const x=W/2, y=(H-blankHeight)/2
    commands.push([
      'q',pt+' 0 0 '+pt+' 0 0 cm',
      '0.10000 w '+[x-pitch,y,2*pitch,blankHeight].map(fmt).join(' ')+' re S',
      line({x,y},{x,y:y+blankHeight},0.1),
      'Q'
    ].join('\n')+'\n')
  }
  page.node.addContentStream(pdf.context.register(pdf.context.flateStream(commands.join(''))))
  pdf.catalog.getOrCreateViewerPreferences().setPrintScaling('None')
  return pdf.save()
}
