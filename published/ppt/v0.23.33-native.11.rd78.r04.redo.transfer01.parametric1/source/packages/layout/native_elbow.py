"""Emit one DrawingML elbow from an Art route with rectangular business-node endpoints."""
import xml.etree.ElementTree as ET

A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'


def anchor(shape, site):
    transform = shape.find(f'{P}spPr/{A}xfrm')
    offset, extent = transform.find(A+'off'), transform.find(A+'ext')
    x, y = int(offset.get('x')), int(offset.get('y'))
    w, h = int(extent.get('cx')), int(extent.get('cy'))
    return [(x+w//2,y),(x,y+h//2),(x+w//2,y+h),(x+w,y+h//2)][site]


def write_elbow(connector, name, source, target, start_site, end_site, bends):
    """Write an H-V-H or H-V-H-V route, coordinates in slide EMUs."""
    start, end = anchor(source, start_site), anchor(target, end_site)
    pts = [start, *bends, end]
    if len(pts) not in (4, 5) or start[0] == end[0] or start[1] == end[1]:
        raise ValueError('Plan another pair of sites or a nondegenerate elbow lane')
    for i,(a,b) in enumerate(zip(pts,pts[1:])):
        if a == b or a[1-i%2] != b[1-i%2]:
            raise ValueError('A native elbow needs alternating orthogonal segments')
    connector.find('.//'+P+'cNvPr').set('name',name)
    pins=connector.find('.//'+P+'cNvCxnSpPr')
    for tag,node,site in [('stCxn',source,start_site),('endCxn',target,end_site)]:
        pin=pins.find(A+tag)
        if pin is None: pin=ET.Element(A+tag); pins.insert(0 if tag=='stCxn' else 1,pin)
        pin.attrib.update(id=node.find('.//'+P+'cNvPr').get('id'),idx=str(site))
    geom=connector.find('.//'+A+'prstGeom')
    geom.set('prst','bentConnector'+str(len(pts)-1))
    av=geom.find(A+'avLst'); av.clear()
    for i in range(len(pts)-3):
        ratio=(pts[i+1][i]-start[i])/(end[i]-start[i])
        ET.SubElement(av,A+'gd',name='adj'+str(i+1),fmla='val '+str(round(100000*ratio)))
    xf=connector.find('.//'+A+'xfrm')
    for i,(axis,flip,ext) in enumerate([('x','flipH','cx'),('y','flipV','cy')]):
        xf.set(flip,'1' if start[i]>end[i] else '0')
        xf.find(A+'off').set(axis,str(min(start[i],end[i])))
        xf.find(A+'ext').set(ext,str(abs(start[i]-end[i])))
