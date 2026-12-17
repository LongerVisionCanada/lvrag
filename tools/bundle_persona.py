#!/usr/bin/env python3
"""Build a read-only runtime bundle for the xiaozhi-server LVRAG provider.

bundle/<era>/<persona>/      (era = the ips/ folder: chunqiu, zhanguo, three-kingdoms, tangshi, songci)
  release/      verified copy of the frozen release (4 files + SHA256SUMS)
  stories.json  stories whose story.yaml says review_status: approved
                (--include-drafts adds drafts; for offline tests only, recorded in bundle.json)
  runtime.json  persona runtime config (persona-private/runtime.json)
  bundle.json   provenance: release manifest SHA, story list, draft flag, SHA256 of every file

The output directory must not exist. Nothing is overwritten.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
# Personas are discovered: ips/<era>/<persona>/ with persona-private/runtime.json.
# Release: universal/releases/<persona>/ (guangong keeps its historical v0.3 directory name).
RELEASE_DIR = {'guangong': 'guangong-v0.3'}


def latest_release(name):
    """<name> or its highest revision <name>-rN (frozen releases are never modified; a fix is a new revision)."""
    base = ROOT / 'universal/releases'
    revs = sorted((int(m.group(1)), d) for d in base.glob(f'{name}-r*')
                  if (m := __import__('re').fullmatch(rf'{name}-r(\d+)', d.name)))
    return revs[-1][1] if revs else base / name


def discover():
    out = {}
    for rt in sorted((ROOT / 'ips').glob('*/*/persona-private/runtime.json')):
        pdir = rt.parents[1]
        if pdir.name in out:
            raise SystemExit(f'STOP: persona {pdir.name} found twice under ips/')
        out[pdir.name] = {'era': pdir.parent.name,
                          'release': latest_release(RELEASE_DIR.get(pdir.name, pdir.name)),
                          'stories': pdir / 'knowledge/original/stories', 'runtime': rt}
    return out


PERSONAS = discover()
RELEASE_FILES = ('approved-atomic-index.json', 'retrieval-records.json', 'retrieval-policy.json',
                 'release-manifest.json', 'SHA256SUMS')
ENGINE = ROOT / 'universal/engine/lvrag_universal_preview_v0_2.py'


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def parse_story_yaml(text):
    """Read the flat keys and inline lists the provider needs; story.yaml is written by us."""
    out = {}
    for key in ('event_id', 'title', 'layer', 'review_status'):
        m = re.search(rf'^{key}:\s*(\S[^#\n]*?)\s*(?:#.*)?$', text, re.M)
        out[key] = m.group(1).strip() if m else None
    for key in ('commands', 'triggers', 'related_facts'):
        m = re.search(rf'^{key}:\s*\[(.*?)\]', text, re.M)
        out[key] = [x.strip() for x in m.group(1).split(',') if x.strip()] if m else []
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--persona', required=True, choices=sorted(PERSONAS))
    ap.add_argument('--out', required=True, help='bundle root; <out>/<era>/<persona> must not exist')
    ap.add_argument('--include-drafts', action='store_true', help='offline testing only')
    a = ap.parse_args()
    cfg = PERSONAS[a.persona]
    target = Path(a.out).expanduser().absolute() / cfg['era'] / a.persona
    if target.exists():
        raise SystemExit(f'STOP: {target} exists; refusing overwrite')

    spec = importlib.util.spec_from_file_location('lvrag_engine', ENGINE)
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    ip, by_id, _ = eng.load_release(cfg['release'])
    if ip != a.persona:
        raise SystemExit('STOP: release persona mismatch')

    runtime = json.loads(cfg['runtime'].read_text(encoding='utf-8'))
    if runtime.get('persona') != a.persona:
        raise SystemExit('STOP: runtime persona mismatch')

    stories, skipped = [], []
    story_dirs = sorted(p for p in cfg['stories'].iterdir() if p.is_dir()) if cfg['stories'].is_dir() else []
    for d in story_dirs:
        meta = parse_story_yaml((d / 'story.yaml').read_text(encoding='utf-8'))
        approved = meta['review_status'] == 'approved'
        if not approved and not a.include_drafts:
            skipped.append(f"{meta['event_id']} ({meta['review_status']})")
            continue
        if meta['event_id'] != d.name:
            raise SystemExit(f'STOP: event_id {meta["event_id"]} != directory {d.name}')
        if approved:
            ytext = (d / 'story.yaml').read_text(encoding='utf-8')
            for part in ('short', 'long'):
                m = re.search(rf'^reviewed_sha256_{part}:\s*([0-9a-f]{{64}})\s*$', ytext, re.M)
                if not m or m.group(1) != sha(d / f'{part}.txt'):
                    raise SystemExit(f'STOP: {d.name}/{part}.txt changed after review (or no review hash); '
                                     f'review it again with tools/review_story.py')
        bad = [f for f in meta['related_facts'] if f not in by_id]
        if bad:
            raise SystemExit(f'STOP: {d.name} references facts not in release: {bad}')
        stories.append({**meta,
                        'short': (d / 'short.txt').read_text(encoding='utf-8').strip(),
                        'long': (d / 'long.txt').read_text(encoding='utf-8').strip()})

    target.mkdir(parents=True, mode=0o755)
    (target / 'release').mkdir(mode=0o755)
    for name in RELEASE_FILES:
        shutil.copyfile(cfg['release'] / name, target / 'release' / name)
    eng.load_release(target / 'release')
    (target / 'stories.json').write_text(
        json.dumps({'persona': a.persona, 'stories': stories}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    shutil.copyfile(cfg['runtime'], target / 'runtime.json')
    files = {str(p.relative_to(target)): sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
    bundle = {'schema': 'lvrag-bundle-v0.2', 'persona': a.persona, 'era': cfg['era'],
              'created_at': dt.datetime.now(dt.timezone.utc).isoformat(),
              'release_manifest_sha256': sha(cfg['release'] / 'release-manifest.json'),
              'records': len(by_id), 'stories': [s['event_id'] for s in stories],
              'drafts_included': a.include_drafts, 'skipped_stories': skipped, 'files': files}
    (target / 'bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for p in target.rglob('*'):
        os.chmod(p, 0o755 if p.is_dir() else 0o644)
    print('BUNDLE PASS:', target)
    print('records:', len(by_id), 'stories:', bundle['stories'], 'drafts_included:', a.include_drafts)
    if skipped:
        print('skipped (not approved):', ', '.join(skipped))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as e:
        print('FAIL CLOSED:', e, file=sys.stderr)
        sys.exit(1)
