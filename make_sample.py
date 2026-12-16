"""Generate the synthetic Practice test coupon. No input files or CAD exports."""
import io
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from project import Hole, excellon


def archive(files):
    stream = io.BytesIO()
    with ZipFile(stream, 'w') as bundle:
        for name, data in files.items():
            bundle.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def xy(x, y):
    return f'X{round(x*1e5)}Y{round(y*1e5)}'


def line(layer, *points):
    layers[layer].append("D10*")
    for i, point in enumerate(points):
        layers[layer].append('G01'+xy(*point)+('D01*' if i else 'D02*'))


def box(layer, x, y, w, h):
    line(layer, (x,y), (x+w,y), (x+w,y-h), (x,y-h), (x,y))


def flash(layer, x, y, aperture):
    layers[layer].extend([f'D{aperture}*', xy(x,y)+'D03*'])


def pin(ref, number, x, y, net='', side='T', dip=False):
    net = net or f'BUS{len(pins)%80:02}'
    size = 1.65 if dip else .85
    pins.append([f'{ref}_{number}', x, y, 'DIP' if dip else 'SMD', side,
                 'C' if dip else 'R', net, 0, 0, size, size, 0, 0, 0])
    for face in ('TB' if dip else side):
        for suffix in ('L','S'):
            flash('G'+face+suffix, x, y, 12 if dip else 11)


def drill(items, expand=False):
    groups = {}
    for h in items:
        points = [(p,None) for p in h.points(50)] if expand else [(h.start,h.end)]
        groups.setdefault(h.diameter, []).extend(points)
    return excellon(dict(sorted(groups.items())))


def point(p):
    return dict(zip(('x','y'), p)) if p else None


def reference_pdf():
    """One deterministic vector page for the source-file viewer."""
    stream = b'BT /F1 14 Tf 34 152 Td (Practice / Drill map - demo only) Tj ET\n'
    stream += b'0.2 w 30 10 210 138 re S\n'
    for h in holes:
        x, y = h.center
        stream += f'{30+3*x:.3f} {148+3*y:.3f} 1 1 re f\n'.encode()
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 270 175] /Contents 4 0 R '
        b'/Resources << /Font << /F1 5 0 R >> >> >>',
        b'<< /Length %d >>\nstream\n'%len(stream) + stream + b'endstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    data = b'%PDF-1.4\n'
    xref = b'xref\n0 6\n0000000000 65535 f \n'
    for i, obj in enumerate(objects,1):
        xref += f'{len(data):010d} 00000 n \n'.encode()
        data += f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    return data+xref+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+str(len(data)).encode()+b'\n%%EOF\n'


# A regular contact grid for exercising picking and transforms, not a circuit.
layers = {key: ['%FSLAX45Y45*%', '%MOMM*%', '%ADD10C,0.18*%',
                '%ADD11R,0.85X0.85*%', '%ADD12C,1.65*%', '%ADD13C,1.0*%', 'D10*']
          for key in ['GKO','GTL','GBL','GTO','GBO','GTS','GBS']}
box('GKO', 0, 0, 70, 46)
pins = []
for i in range(16):
    pin('USB1', f'A{i+1}', 23, -15-i*1.1, {5:'DP_IN', 6:'DM_IN'}.get(i))
    t = 26+i*1.2
    for j,(x,y) in enumerate([(t,-12),(46,-14-i*1.2),(t,-34),(24.5,-14-i*1.2)]):
        n = 16*j+i+1
        pin('U2', n, x, y, {49:'SWCLK', 54:'DP_IN', 55:'DM_IN'}.get(n))
box('GTO', 25.5, -13, 19.5, 20)
box('GTO', 33, -20.5, 4, 4)
for i in range(16):
    x = 26+i*1.2
    for y,dy in [(-12,1),(-34,-1)]:
        line('GTL', (x,y), (x,y+dy*1.6), (x+(.8 if i>=8 else -.8),y+dy*2.4))
    y = -14-i*1.2
    line('GTL', (46,y), (48,y), (50,y+(2 if i<8 else -2)))
    line('GTL', (23,-15-i*1.1), (21,-15-i*1.1), (19,-15-i*1.1+(2 if i<8 else -2)))
for side in ('GTO','GBO'):
    box(side, 1, -1, 68, 44)
    for x in (4,43):
        box(side, x, -3.2, 22, 2.6)
refs = ['STATUS_LED','POWER_LED']+[f'R{i}' for i in range(1,26)]+[f'C{i}' for i in range(1,26)]
for i,ref in enumerate(refs):
    x, y = [7,15,54,62][i//13], -10-i%13*2.15
    face = 'B' if i>=49 else 'T'
    pin(ref, 1, x, y, 'DP_IN' if i==0 else '', side=face)
    pin(ref, 2, x+2.3, y, side=face)
    box('G'+face+'O', x-.85, y+.8, 4, 1.6)
vias = [Hole((8+3*i,-41),.5) for i in range(19)]
vias += [Hole((8+3*i,-7),.5) for i in range(18)]
for layer in ('GTL','GBL','GTS','GBS'):
    for h in vias:
        flash(layer, *h.start, 13)
headers = []
for j,x0 in enumerate([6,45]):
    for i in range(10):
        x = x0+2*i
        pin(f'H{j+1}', i+1, x, -4.5, 'SWCLK' if (j,i)==(0,2) else '', dip=True)
        headers.append(Hole((x,-4.5), [.85,.95,1.05,1.15][i%4]))
mounts = [Hole((x,y), 2.5) for x in (2.8,67.2) for y in (-2.8,-43.2)]
slots = [Hole((x,y), .6, (x+length,y)) for x,length in [(14,.9),(54,1.2)] for y in (-2,-43.5)]
holes = vias+slots+headers+mounts
fields = 'PIN_NAME PIN_X PIN_Y PIN_TYPE LAYER PAD_SHAPE NET_NAME A B PAD_SIZEX PAD_SIZEY C D PAD_ANGLE'
probe = dict(lengthUnit='mm', pins=dict(fields=fields.split(),rows=pins+[pins[0]]),
             components=dict(fields=['COMPONENT_NAME'],rows=[[r] for r in ['USB1','U2','H1','H2']+refs]))
cam = {'Practice.'+key:'\n'.join(rows+['M02*','']) for key,rows in layers.items()}
cam.update({'FlyingProbeTesting.json':json.dumps(probe),
            'Drill_PTH_Through_Via.drl':drill(vias), 'Drill_PTH.drl':drill(slots+headers),
            'Drill_NPTH.drl':drill(mounts)})
doc = dict(unit='mm',bounds=dict(left=0,bottom=-46,right=70,top=0),
           holes=[dict(start=point(h.start),end=point(h.end),diameter=h.diameter,
                       plated=h not in mounts) for h in holes])
output = Path(__file__).parent/'tests'
output.mkdir(exist_ok=True)
(output/'Practice-CAM.zip').write_bytes(archive(cam))
(output/'Practice-LUT.zip').write_bytes(archive({
    '00-Reference.pdf':reference_pdf(), 'Gerber-CAM-open-vias.zip':archive(cam), 'holes.json':json.dumps(doc),
    '03-Drill-chain.drl':drill(holes,True), '04-Original-G85.drl':drill(holes)}))
