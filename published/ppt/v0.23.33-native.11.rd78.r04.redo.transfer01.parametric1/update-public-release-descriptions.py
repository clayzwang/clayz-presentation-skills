"""Update the approved release prose without changing tags or uploaded assets."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def api(endpoint, payload=None):
    args = ['gh', 'api', endpoint]
    if payload is not None:
        args.extend(['--method', 'PATCH', '--input', '-'])
    return json.loads(subprocess.check_output(args, text=True, input=payload))


def digest(text):
    return hashlib.sha256((text or '').encode()).hexdigest()


def main():
    repo = os.environ['GITHUB_REPOSITORY']
    if repo != 'clayzwang/clayz-presentation-skills' or api(f'repos/{repo}')['private']:
        raise ValueError('Expected the public presentation-tool repository')
    rows = json.loads(Path(sys.argv[1]).read_bytes())
    for row in rows:
        endpoint = f"repos/{repo}/releases/{int(row['id'])}"
        current = api(endpoint)
        if current['tag_name'] != row['tag'] or current['draft']:
            raise ValueError(f"Release identity changed for {row['tag']}")
        if current.get('body') == row['body']:
            print(row['tag'], 'verified')
            continue
        if digest(current.get('body')) != row['original_sha256']:
            raise ValueError(f"Release description changed concurrently for {row['tag']}")
        returned = api(endpoint, json.dumps({'body': row['body']}, ensure_ascii=False))
        if returned.get('body') != row['body'] or returned.get('tag_name') != row['tag']:
            raise ValueError(f"Edited description did not read back for {row['tag']}")
        print(row['tag'], 'updated')


if __name__ == '__main__':
    main()
