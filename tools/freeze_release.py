#!/usr/bin/env python3
"""Freeze a persona's human-approved claims into an LVRAG release (schema lvrag-generic-preview-v0.1).

  freeze_release.py <persona> [--releases universal/releases]

Inputs (ips/<era>/<persona>/knowledge/evaluation/): review-packet.json, review-decisions.json
(written by the reviewer with tools/record_review.py; its packet SHA256 must match).
Only approved_as_attributed_record claims go in; rejected and unreviewed ones are left out.
Output universal/releases/<persona>/ must not exist (frozen releases are never modified):
approved-atomic-index.json, retrieval-records.json, retrieval-policy.json, release-manifest.json,
SHA256SUMS. The result is checked with the LVRAG engine's own load_release() before success.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'universal/engine/lvrag_universal_preview_v0_2.py'
FILES = ('approved-atomic-index.json', 'retrieval-records.json', 'retrieval-policy.json')


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def persona_dir(pid):
    hits = [p for p in (ROOT / 'ips').glob(f'*/{pid}') if (p / 'knowledge').is_dir()]
    if len(hits) != 1:
        raise SystemExit(f'STOP: persona {pid!r} not found exactly once under ips/*/')
    return hits[0]


def dump(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('persona')
    ap.add_argument('--releases', default=str(ROOT / 'universal/releases'))
    ap.add_argument('--revision', type=int, help='freeze a corrected release as <persona>-rN (N>=2); the old release stays as it is')
    a = ap.parse_args()
    ev = persona_dir(a.persona) / 'knowledge/evaluation'
    packet_raw = (ev / 'review-packet.json').read_bytes()
    packet = json.loads(packet_raw)
    dec_path = ev / 'review-decisions.json'
    if not dec_path.exists():
        raise SystemExit('STOP: no review-decisions.json; the reviewer records decisions with tools/record_review.py')
    dec_raw = dec_path.read_bytes()
    dec = json.loads(dec_raw)
    if dec['review_packet_sha256'] != sha_bytes(packet_raw):
        raise SystemExit('STOP: review packet changed after review; review again')
    if dec['ip_id'] != a.persona or packet['ip_id'] != a.persona:
        raise SystemExit('STOP: persona mismatch')
    approved = [r for r in packet['records']
                if dec['decisions'].get(r['knowledge_id'], {}).get('decision') == 'approved_as_attributed_record']
    if not approved:
        raise SystemExit('STOP: nothing approved')
    target = Path(a.releases) / (a.persona if not a.revision else f'{a.persona}-r{a.revision}')
    supersedes = None
    if a.revision:
        if a.revision < 2:
            raise SystemExit('STOP: --revision starts at 2')
        prev = Path(a.releases) / (a.persona if a.revision == 2 else f'{a.persona}-r{a.revision - 1}')
        if not prev.exists():
            raise SystemExit(f'STOP: previous release {prev} not found')
        supersedes = prev.name
    if target.exists():
        raise SystemExit(f'STOP: {target} exists; frozen releases are never modified')

    records = [{'id': r['knowledge_id'], 'title': r['title'], 'claim': r['claim'], 'quote': r['quote'],
                'quote_span': r['quote_span'], 'span_basis': r.get('span_basis', 'exact'),
                'evidence_limitation': r['evidence_limitation'],
                'review_note': dec['decisions'][r['knowledge_id']]['note'],
                'source_layer': r['source_layer'], 'source_title': r['source_title'], 'source_url': r['source_url'],
                'source_revid': r['source_revid'], 'source_sha256': r['source_sha256'],
                'card_sha256': r['card_sha256'], 'related_annotations': []} for r in approved]
    packet_sha, dec_sha = sha_bytes(packet_raw), sha_bytes(dec_raw)
    blocked = packet.get('blocked_phrases', [])
    unreachable = [(r['knowledge_id'], p) for r in approved for p in r['phrases'] if any(b in p for b in blocked)]
    if unreachable:
        print('warning: trigger phrases containing a blocked phrase never match:', unreachable)
    files = {
        FILES[0]: dump({'ip_id': a.persona, 'schema': 'lvrag-approved-index-v0.2',
                        'decisions_sha256': dec_sha, 'final_review_packet_sha256': packet_sha,
                        'documents': records}),
        FILES[1]: dump({'schema': 'lvrag-retrieval-records-v0.1', 'ip_id': a.persona, 'records': records}),
        FILES[2]: dump({'schema': 'lvrag-policy-v0.1', 'ip_id': a.persona, 'blocked_phrases': blocked,
                        'topics': [{'id': r['knowledge_id'], 'phrases': r['phrases']} for r in approved]}),
    }
    manifest = dump({'schema': 'lvrag-generic-preview-v0.1', 'ip_id': a.persona,
                     'review_scope': 'attributed_historical_record_only',
                     'files': {n: sha_bytes(b) for n, b in files.items()},
                     'source_index_sha256': sha_bytes(files[FILES[0]]),
                     'source_decisions_sha256': dec_sha, 'source_packet_sha256': packet_sha,
                     'reviewer': dec['reviewer'], 'reviewed_at': dec['reviewed_at'],
                     'frozen_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
                     'approved': len(approved), 'left_out': len(packet['records']) - len(approved),
                     **({'supersedes': supersedes} if supersedes else {})})
    tmp = target.with_name(target.name + '.tmp')
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for n, b in files.items():
        (tmp / n).write_bytes(b)
    (tmp / 'release-manifest.json').write_bytes(manifest)
    (tmp / 'SHA256SUMS').write_text(''.join(f'{sha_bytes(b)}  {n}\n' for n, b in
                                            (*files.items(), ('release-manifest.json', manifest))), encoding='utf-8')
    spec = importlib.util.spec_from_file_location('lvrag_engine', ENGINE)
    eng = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(eng)
    try:
        ip, by_id, _ = eng.load_release(tmp)
    except Exception:
        shutil.rmtree(tmp)
        raise
    tmp.rename(target)
    print(f'RELEASE FROZEN: {target}  ip={ip} records={len(by_id)} left_out={len(packet["records"]) - len(approved)}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as e:
        print('FAIL CLOSED:', e, file=sys.stderr)
        sys.exit(1)
