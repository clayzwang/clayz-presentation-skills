"""RD gate for declared native elbows. Evidence must come from real client move/save/reopen tests."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET


def check(pptx, page, routes, reports):
    with ZipFile(pptx) as archive:
        root = ET.fromstring(archive.read(f'ppt/slides/slide{page}.xml'))
    objects = {s.get('id'): s.get('name') for s in root.findall('.//{*}cNvPr')}
    connectors = root.findall('.//{*}cxnSp')
    for name, (start, end) in routes.items():
        matches = [c for c in connectors if c.find('.//{*}cNvPr').get('name') == name]
        if len(matches) != 1:
            raise ValueError(f'{name}: expected exactly one connector')
        c = matches[0]
        if c.find('.//{*}prstGeom').get('prst') not in {f'bentConnector{i}' for i in range(2,6)}:
            raise ValueError(f'{name}: expected native elbow geometry')
        for tag, expected in [('stCxn',start),('endCxn',end)]:
            pin = c.find('.//{*}'+tag)
            if pin is None or objects.get(pin.get('id')) != expected:
                raise ValueError(f'{name}: incorrect {tag}')
        arrow=c.find('.//{*}tailEnd')
        if arrow is None or arrow.get('type','none')=='none':
            raise ValueError(f'{name}: missing directional arrow')
        for node in [start, end]:
            r = reports[node]
            if (r['source_sha256'] != hashlib.sha256(Path(pptx).read_bytes()).hexdigest()
                or r['slide_number'] != page or r['shape_name'] != node
                or not any(r['commanded_move']) or name not in r['geometry_followed_connector_names']):
                raise ValueError(f'{name}: missing verified movement of {node}')
            for phase in ['original_connectors','after_move','after_reopen']:
                edge=r[phase][name]
                if (edge['StartShape'],edge['EndShape']) != (start,end):
                    raise ValueError(f'{name}: business-node binding lost at {phase}')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('presentation',type=Path)
    parser.add_argument('page',type=int)
    parser.add_argument('routes',type=Path)
    parser.add_argument('reports',type=Path,nargs='+')
    args=parser.parse_args()
    evidence=[json.loads(p.read_bytes()) for p in args.reports]
    check(args.presentation,args.page,json.loads(args.routes.read_bytes()),{r['shape_name']:r for r in evidence})
    print('verified')
