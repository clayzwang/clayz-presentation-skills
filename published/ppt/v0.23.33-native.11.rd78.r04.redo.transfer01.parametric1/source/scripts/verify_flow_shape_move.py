"""Exercise an editable node and its incident connectors in LibreOffice Impress."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

import uno


def property_value(name, value):
    item = uno.createUnoStruct('com.sun.star.beans.PropertyValue')
    item.Name, item.Value = name, value
    return item


def get_desktop(endpoint):
    context = uno.getComponentContext()
    resolver = context.ServiceManager.createInstanceWithContext(
        'com.sun.star.bridge.UnoUrlResolver', context)
    for _ in range(100):
        try:
            remote = resolver.resolve(f'uno:{endpoint};urp;StarOffice.ComponentContext')
        except uno.getClass('com.sun.star.connection.NoConnectException'):
            time.sleep(0.1)
        else:
            return remote.ServiceManager.createInstanceWithContext(
                'com.sun.star.frame.Desktop', remote)
    raise RuntimeError('LibreOffice test process did not open its private pipe')


def object_name(shape):
    return shape.getName() if shape is not None else None


def point(value):
    return [value.X, value.Y]


def shape_record(shape):
    value = {'name': object_name(shape), 'position': point(shape.getPosition())}
    info = shape.getPropertySetInfo()
    props = {
        'StartShape': object_name, 'EndShape': object_name,
        'StartGluePointIndex': int, 'EndGluePointIndex': int,
        'StartPosition': point, 'EndPosition': point,
        'EdgeStartPoint': point, 'EdgeEndPoint': point,
    }
    for name, parse in props.items():
        if info.hasPropertyByName(name):
            prop = shape.getPropertyValue(name)
            value[name] = parse(prop) if prop is not None else None
    return value


def capture(page, target):
    shapes = [page.getByIndex(i) for i in range(page.getCount())]
    matches = [s for s in shapes if object_name(s) == target]
    if len(matches) != 1:
        raise ValueError(f'Expected one editable shape named {target!r}, found {len(matches)}')
    connectors = []
    for shape in shapes:
        if shape.supportsService('com.sun.star.drawing.ConnectorShape'):
            row = shape_record(shape)
            if target in (row.get('StartShape'), row.get('EndShape')):
                connectors.append(row)
    return matches[0], {row['name']: row for row in connectors}


def close_enough(actual, expected):
    return actual is not None and expected is not None and all(
        abs(a - b) <= 1 for a, b in zip(actual, expected, strict=True))


def endpoints_follow_move(before, after, node, dx, dy):
    for side in ('Start', 'End'):
        point_before = before.get('Edge' + side + 'Point')
        if point_before is None:
            return False
        expected = point_before
        if before.get(side + 'Shape') == node:
            expected = [point_before[0] + dx, point_before[1] + dy]
        if not close_enough(after.get('Edge' + side + 'Point'), expected):
            return False
    return True


def connector_geometry(before, after, reopened, retained, node, dx, dy):
    results = {}
    for label, state in (('after_move', after), ('after_reopen', reopened)):
        results[label] = [name for name in retained
                          if endpoints_follow_move(before[name], state[name], node, dx, dy)]
    results['both'] = [name for name in retained
                       if name in results['after_move'] and name in results['after_reopen']]
    return results


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def start_app(tmp):
    endpoint = f'pipe,name=rd78-{uuid.uuid4().hex}'
    process = subprocess.Popen([
        'soffice', '-env:UserInstallation=' + (tmp / 'profile').as_uri(),
        '--headless', '--norestore', '--nofirststartwizard',
        '--accept=' + endpoint + ';urp;StarOffice.ServiceManager',
    ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return process, endpoint


def check(source, slide, node, dx, dy, modified, *, isolated_source_copy=False):
    with tempfile.TemporaryDirectory(prefix='rd78-impress-') as dir_name:
        workspace = Path(dir_name)
        source_sha = sha(source)
        input_path = source
        if isolated_source_copy:
            input_path = workspace / 'client-input.pptx'
            input_path.write_bytes(source.read_bytes())
            if sha(input_path) != source_sha:
                raise ValueError('PPTX changed while staging the isolated client input')
        process, endpoint = start_app(workspace)
        try:
            desktop = get_desktop(endpoint)
            options = (property_value('Hidden', True), property_value('ReadOnly', False))
            doc = desktop.loadComponentFromURL(input_path.as_uri(), '_blank', 0, options)
            if doc is None:
                raise RuntimeError('LibreOffice did not open the original PPTX')
            page = doc.getDrawPages().getByIndex(slide - 1)
            shape, before = capture(page, node)
            position = shape.getPosition()
            initial = point(position)
            position.X += dx
            position.Y += dy
            shape.setPosition(position)
            moved_shape, after = capture(page, node)
            moved = point(moved_shape.getPosition())
            doc.storeAsURL(modified.as_uri(), (
                property_value('FilterName', 'Impress MS PowerPoint 2007 XML'),
                property_value('Overwrite', False),
            ))
            doc.close(True)
            doc = desktop.loadComponentFromURL(modified.as_uri(), '_blank', 0, options)
            shape, reopened = capture(doc.getDrawPages().getByIndex(slide - 1), node)
            final = point(shape.getPosition())
            doc.close(True)
            desktop.terminate()
            endpoint_keys = ('StartShape', 'EndShape', 'StartGluePointIndex', 'EndGluePointIndex')
            retained = [name for name, row in before.items()
                        if all((other := items.get(name)) is not None
                               and all(other.get(key) == row.get(key) for key in endpoint_keys)
                               for items in (after, reopened))]
            geometry = connector_geometry(before, after, reopened, retained, node, dx, dy)
            followed = geometry['both']
            if sha(source) != source_sha:
                raise ValueError('The submitted PPTX changed during the client check')
            return {
                'client': 'LibreOffice Impress via UNO',
                'source_sha256': source_sha, 'modified_copy_sha256': sha(modified),
                'input_method': 'isolated_exact_byte_copy' if isolated_source_copy else 'original_path',
                'slide_number': slide, 'shape_name': node, 'unit': '1/100 mm',
                'original_position': initial, 'commanded_move': [dx, dy],
                'moved_position': moved, 'reopened_position': final,
                'original_connectors': before, 'after_move': after, 'after_reopen': reopened,
                'retained_connector_names': retained,
                'after_move_geometry_followed_connector_names': geometry['after_move'],
                'after_reopen_geometry_followed_connector_names': geometry['after_reopen'],
                'geometry_followed_connector_names': followed,
                'move_and_attachments_verified': (
                    moved == [initial[0] + dx, initial[1] + dy]
                    and close_enough(final, moved)
                    and bool(before) and set(followed) == set(before)
                ),
                'scope': 'Native Impress load, programmatic move, PPTX save-as and reopen.',
            }
        except RuntimeError as error:
            if process.poll() is not None:
                _, diagnostic = process.communicate(timeout=10)
                message = diagnostic.decode('utf-8', errors='replace').strip()
                if message:
                    raise RuntimeError(f'{error}: {message}') from error
            raise
        finally:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('modified', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--slide', required=True, type=int)
    parser.add_argument('--node', required=True)
    parser.add_argument('--dx', type=int, default=500)
    parser.add_argument('--dy', type=int, default=400)
    parser.add_argument('--require-verified', action='store_true',
                        help='Save the observed result, then exit 1 if the tested move or reopen fails')
    parser.add_argument('--isolated-source-copy', action='store_true',
                        help='For self-contained PPTX, load an exact private copy for each client test')
    args = parser.parse_args()
    if args.modified.exists() or args.report.exists():
        raise ValueError('Use a new modified copy and report')
    report = check(args.source.resolve(), args.slide, args.node, args.dx, args.dy,
                   args.modified.resolve(), isolated_source_copy=args.isolated_source_copy)
    with args.report.open('x', encoding='utf-8') as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write('\n')
    return 1 if args.require_verified and not report['move_and_attachments_verified'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
