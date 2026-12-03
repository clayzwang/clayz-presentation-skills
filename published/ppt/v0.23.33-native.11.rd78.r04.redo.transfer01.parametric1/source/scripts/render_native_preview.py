#!/usr/bin/env python3
"""Render a native Art prototype before visual locking; never infer quality."""
import argparse,hashlib,json,pathlib,subprocess,datetime,re,os

def ref(p):
    p=pathlib.Path(p).resolve()
    return dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size)


def projected_art_graph(packet_path):
    """Use the verified Copy snapshot already projected to the Art packet."""
    packet_path = pathlib.Path(packet_path).resolve(strict=True)
    packet = json.loads(packet_path.read_bytes())
    if (packet.get('contract'), packet.get('stage')) != ('io.clayz.presentation.professional-input/2.0', 'art'):
        raise ValueError('The current Art professional packet is required')
    record = packet['content_files']['graph']
    graph_path = pathlib.Path(record['path'])
    if graph_path.is_symlink() or not graph_path.resolve().is_relative_to(packet_path.parent):
        raise ValueError('Projected Copy graph must be local to the current Art packet')
    raw = graph_path.read_bytes()
    if (len(raw), hashlib.sha256(raw).hexdigest()) != (record['bytes'], record['sha256']):
        raise ValueError('Projected Copy graph identity changed')
    graph = json.loads(raw)
    if graph.get('contract') != 'io.clayz.presentation.copy-graph/1.0':
        raise ValueError('The projected Copy graph contract is unsupported')
    return graph


def projected_art_slide_ids(packet_path):
    return [page['id'] for page in projected_art_graph(packet_path)['pages']]

def font_environment(directory, font_file, font_family, fontconfig=None):
    """Bind an explicit font to this render process before any PDF conversion.

    This does not install fonts, choose a route, or prove rendered glyph quality.
    A config file is optional only when the inherited environment resolves the
    exact requested file. Always persist the resolution, including rejection.
    """
    directory=pathlib.Path(directory)
    expected=pathlib.Path(font_file).resolve(strict=True)
    if not isinstance(font_family,str) or not font_family.strip():
        raise ValueError('Explicit font family required')
    env=os.environ.copy()
    if fontconfig is not None:
        config=pathlib.Path(fontconfig).resolve(strict=True)
        env['FONTCONFIG_FILE']=str(config)
    else:
        config=pathlib.Path(env['FONTCONFIG_FILE']).resolve(strict=True) if env.get('FONTCONFIG_FILE') else None
    # Isolated writable caches/config; preserve system PATH and runtime bindings.
    env.update(XDG_CACHE_HOME=str(directory/'cache'),XDG_CONFIG_HOME=str(directory/'config'),GSETTINGS_BACKEND='memory')
    for name in ('cache','config'):(directory/name).mkdir(exist_ok=False)
    r=subprocess.run(['fc-match','--format=%{file}',font_family],capture_output=True,text=True,env=env)
    actual=pathlib.Path(r.stdout.strip()) if r.returncode==0 and r.stdout.strip() else None
    observed=ref(actual) if actual and actual.is_file() else None
    record={'requested_family':font_family,'expected_font':ref(expected),
            'fontconfig':ref(config) if config else None,'resolved_font':observed,
            'command_returncode':r.returncode,'stderr':r.stderr,
            'environment':{k:env.get(k) for k in ('FONTCONFIG_FILE','XDG_CACHE_HOME','XDG_CONFIG_HOME','GSETTINGS_BACKEND')},
            'file_identity_matches':bool(observed and observed['sha256']==ref(expected)['sha256']),
            'quality_status':'unverified','scope':'Process font resolution only; PDF fonts and page glyphs remain due.'}
    (directory/'font-environment.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    if not record['file_identity_matches']:
        raise ValueError('Requested font file does not resolve in rendering environment; PDF conversion not started')
    return env,record

def render(pptx,directory,slide_ids=None,*,font_file=None,font_family=None,fontconfig=None,training_run=None):
    pptx=pathlib.Path(pptx).resolve();directory=pathlib.Path(directory).resolve()
    directory.mkdir(parents=True,exist_ok=False)
    if font_file is None or font_family is None:
        raise ValueError('Native preview requires explicit font_file and font_family; bind the task font before rendering')
    env,font_record=font_environment(directory,font_file,font_family,fontconfig)
    def run(cmd):
        r=subprocess.run(list(map(str,cmd)),capture_output=True,text=True,env=env)
        if r.returncode: raise RuntimeError(r.stdout+r.stderr)
        return r.stdout+r.stderr
    command = ['libreoffice', '-env:UserInstallation='+ (directory/'lo-profile').as_uri(),
               '--headless', '--convert-to', 'pdf', '--outdir', str(directory), str(pptx)]
    if training_run is None:
        (directory/'libreoffice.log').write_text(run(command))
    else:
        import sys
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
        from packages.workflow3 import training_operations
        process = training_operations.start_office(training_run, command, env, pptx, directory)
        log, _ = process.communicate()
        (directory/'libreoffice.log').write_text(log)
        if process.returncode:
            raise RuntimeError(log)
    pdf=directory/pptx.with_suffix('.pdf').name
    (directory/'pdffonts.txt').write_text(run(['pdffonts',pdf]))
    run(['pdftoppm','-png','-scale-to','1600',pdf,directory/'slide'])
    files=sorted(directory.glob('slide-*.png'))
    if not files: raise ValueError('native prototype produced no images')
    ids=slide_ids if slide_ids is not None else [f'S{i:02}' for i in range(1,len(files)+1)]
    if len(ids)!=len(files) or len(set(ids))!=len(ids) or any(not isinstance(s,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',s) for s in ids):
        raise ValueError('Art slide identities must safely cover rendered physical pages once')
    for sid,p in zip(ids,files):p.rename(directory/(sid+'.png'))
    manifest=dict(contract='io.clayz.presentation.native-art-preview/1.0',created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),pptx=ref(pptx),pdf=ref(pdf),backend='LibreOffice + Poppler',font_environment=ref(directory/'font-environment.json'),slides=[dict(slide_id=sid,**ref(directory/(sid+'.png'))) for sid in ids],limitations=['Actual native prototype; not final Output evidence.','Rendering alone does not establish visual or content quality.','PowerPoint and WPS are not observed.'])
    manifest_path = directory/'manifest.json'
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    if training_run is not None:
        training_operations.observe(training_run, "full_deck_renders", manifest_path)
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('pptx',type=pathlib.Path);p.add_argument('--directory',type=pathlib.Path,required=True);inputs=p.add_mutually_exclusive_group();inputs.add_argument('--copy-graph',type=pathlib.Path,help='Exact Copy interface output; use its fixed page identities');inputs.add_argument('--art-content',type=pathlib.Path,help='Historical artifact replay only');p.add_argument('--art-packet', type=pathlib.Path, help='Read page identities from the current Art packet and its local Copy snapshot');p.add_argument('--font-file',type=pathlib.Path,required=True);p.add_argument('--font-family',required=True);p.add_argument('--fontconfig',type=pathlib.Path);p.add_argument('--training-run',type=pathlib.Path);a=p.parse_args()
    if a.art_packet:
        ids = projected_art_slide_ids(a.art_packet)
    elif a.copy_graph:
        import sys
        sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
        from packages.copy_graph.model import require_valid
        graph=require_valid(json.loads(a.copy_graph.read_text(encoding='utf-8')))
        ids=[s['id'] for s in graph['pages']]
    else:
        content=json.loads(a.art_content.read_text()) if a.art_content else None
        ids=[s['slide_id'] for s in content['slides']] if content else None
    m=render(a.pptx,a.directory,ids,font_file=a.font_file,font_family=a.font_family,fontconfig=a.fontconfig,training_run=a.training_run);print(json.dumps(dict(pages=len(m['slides']),manifest=str(a.directory/'manifest.json'))))
