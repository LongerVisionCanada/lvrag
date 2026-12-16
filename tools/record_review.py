#!/usr/bin/env python3
"""Record the HUMAN reviewer's decisions on a persona's review packet.

  record_review.py <persona> --reviewer <name> --approve-all [--reject ID ...] [--note TEXT]
  record_review.py <persona> --reviewer <name> --approve ID ... [--reject ID ...]

Writes ips/<era>/<persona>/knowledge/evaluation/review-decisions.json, bound to the SHA256 of
review-packet.json (re-running build_review_packet.py invalidates the decisions).
It must be run by the reviewer at a terminal: it asks you to type the persona id to confirm,
and refuses to run without an interactive stdin. Claude does not run this tool.
IDs not approved or rejected stay NEEDS_REVIEW and are left out of the release.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def persona_dir(pid):
    hits = [p for p in (ROOT / 'ips').glob(f'*/{pid}') if (p / 'knowledge').is_dir()]
    if len(hits) != 1:
        raise SystemExit(f'STOP: persona {pid!r} not found exactly once under ips/*/')
    return hits[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('persona')
    ap.add_argument('--reviewer', required=True)
    ap.add_argument('--approve-all', action='store_true')
    ap.add_argument('--approve', nargs='*', default=[])
    ap.add_argument('--reject', nargs='*', default=[])
    ap.add_argument('--note', default='', help='applies to every decision in this run')
    a = ap.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit('STOP: run this yourself at a terminal (interactive confirmation required)')
    ev = persona_dir(a.persona) / 'knowledge/evaluation'
    raw = (ev / 'review-packet.json').read_bytes()
    packet = json.loads(raw)
    ids = [r['knowledge_id'] for r in packet['records']]
    unknown = [i for i in a.approve + a.reject if i not in ids]
    if unknown:
        raise SystemExit(f'STOP: unknown IDs {unknown}')
    if set(a.approve) & set(a.reject):
        raise SystemExit('STOP: an ID is both approved and rejected')
    approve = [i for i in ids if i not in a.reject] if a.approve_all else a.approve
    print(f'{packet["name"]}：{len(ids)} 条；批准 {len(approve)}，否决 {len(a.reject)}，'
          f'待审 {len(ids) - len(approve) - len(a.reject)}')
    for r in packet['records']:
        mark = '批准' if r['knowledge_id'] in approve else '否决' if r['knowledge_id'] in a.reject else '待审'
        print(f'  [{mark}] {r["knowledge_id"]} {r["title"]}')
    if input(f'确认请输入人物 ID（{a.persona}）：').strip() != a.persona:
        raise SystemExit('cancelled; nothing written')
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    out = ev / 'review-decisions.json'
    if out.exists():
        shutil.copyfile(out, ev / f'review-decisions.json.before-{now.replace(":", "")}.bak')
    decisions = {i: {'decision': 'approved_as_attributed_record' if i in approve else 'rejected',
                     'note': a.note or '人工审核：只批准归属式断言（据某书记载／某作品原文），保留引文范围与适用边界。'}
                 for i in approve + a.reject}
    out.write_text(json.dumps({'schema_version': 'lvrag-review-decisions-v0.2', 'ip_id': a.persona,
                               'review_scope': 'attributed_historical_record_only',
                               'review_packet_sha256': hashlib.sha256(raw).hexdigest(),
                               'reviewer': a.reviewer, 'reviewed_at': now,
                               'decisions': decisions}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('written:', out)


if __name__ == '__main__':
    main()
