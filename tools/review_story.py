#!/usr/bin/env python3
"""Human review of one LVRAG story (short + long versions).

  python3 tools/review_story.py --persona guangong --id yan-liang-200 --reviewer lvision
  python3 tools/review_story.py --persona guangong --id yan-liang-200 --check-only
  python3 tools/review_story.py --persona libai --batch --reviewer lvision
      (batch: every story of the persona that is not yet approved, one decision for all)

Shows both texts and every quote with its place in the source text; quotes must occur
verbatim in the source or review is refused. The decision is yours: a = approve,
r = needs changes, q = quit. A reason of at least 15 characters and a typed YES are
required. On approval, the SHA256 of short.txt and long.txt are written into story.yaml;
bundle_persona.py refuses an approved story whose text no longer matches them.
A backup of story.yaml is written before any change. Nothing is ever approved automatically.
"""
import argparse
import datetime as dt
import hashlib
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# personas are discovered: ips/<era>/<persona>/knowledge/original/stories/
STORIES = {d.parents[2].name: d for d in sorted((ROOT / 'ips').glob('*/*/knowledge/original/stories')) if d.is_dir()}
DECISIONS = {'a': 'approved', 'r': 'needs_changes'}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def field(text, key):
    m = re.search(rf'^{key}:\s*(\S[^#\n]*?)\s*(?:#.*)?$', text, re.M)
    return m.group(1).strip() if m else None


def quotes(text):
    m = re.search(r'^quotes:\n((?:[ \t]+-[^\n]*\n)+)', text, re.M)
    return [q.strip()[1:].strip() for q in m.group(1).splitlines()] if m else []


def check(d):
    meta = (d / 'story.yaml').read_text(encoding='utf-8')
    src_rel = field(meta, 'source_file')
    src = (ROOT / src_rel).read_text(encoding='utf-8') if src_rel else ''
    problems, located = [], []
    if field(meta, 'event_id') != d.name:
        problems.append('event_id does not match the directory name')
    # novel = 《封神演义》等公有领域神魔小说，folktale = 青空文库公有领域民间故事；只用于二次元人物；《三国演义》仍然排除
    if field(meta, 'layer') not in ('zhengshi', 'zishu', 'peizhu', 'culture', 'original', 'works', 'novel', 'folktale'):
        problems.append(f"layer {field(meta, 'layer')!r} is not an allowed layer (演义 is excluded)")
    qs = quotes(meta)
    if not qs:
        problems.append('no quotes')
    flat = re.sub(r'\s+', '', src)  # poems are stored one line per paragraph
    for q in qs:
        n = src.count(q) or flat.count(q)
        if n == 0:
            problems.append(f'quote not found verbatim in source: {q}')
        else:
            t = src if q in src else flat
            i = t.find(q)
            located.append((q, i, t[max(0, i - 40):i] + '【' + q + '】' + t[i + len(q):i + len(q) + 40]))
    texts = {k: (d / f'{k}.txt').read_text(encoding='utf-8').strip() for k in ('short', 'long')}
    return meta, problems, located, texts


def record(d, status, reviewer, note):
    p = d / 'story.yaml'
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    shutil.copy2(p, d / f'story.yaml.before-review-{stamp}.bak')
    text = p.read_text(encoding='utf-8')
    text = re.sub(r'^review_status:.*$', f'review_status: {status}', text, flags=re.M)
    text = re.sub(r'^reviewer:.*$', f'reviewer: {reviewer}', text, flags=re.M)
    text = re.sub(r'^(reviewed_at|review_note|reviewed_sha256_short|reviewed_sha256_long):.*\n', '', text, flags=re.M)
    note_q = note.replace('\\', '\\\\').replace('"', '\\"')
    text = text.rstrip('\n') + '\n' + (
        f'reviewed_at: {dt.datetime.now(dt.timezone.utc).isoformat()}\n'
        f'review_note: "{note_q}"\n'
        f'reviewed_sha256_short: {sha(d / "short.txt")}\n'
        f'reviewed_sha256_long: {sha(d / "long.txt")}\n')
    p.write_text(text, encoding='utf-8')
    print('SAVED', p)


def batch(a):
    if not sys.stdin.isatty():
        raise SystemExit('STOP: run this yourself at a terminal')
    todo = []
    for d in sorted(p for p in STORIES[a.persona].iterdir() if p.is_dir()):
        meta, problems, located, texts = check(d)
        if field(meta, 'review_status') == 'approved':
            continue
        print(f"\n======== {field(meta, 'title')} ({d.name}) layer={field(meta, 'layer')}")
        print(texts['long'])
        if problems:
            print('CHECK FAIL:'); [print(' -', p) for p in problems]
            raise SystemExit(1)
        todo.append(d)
    if not todo:
        print('nothing to review'); return
    print(f'\n{len(todo)} stories above; every quote occurs verbatim in its source.')
    if not a.reviewer:
        raise SystemExit('STOP: --reviewer is required to record a decision')
    choice = input('Decision for ALL of them [a = approve all / q = quit]: ').strip().lower()
    if choice != 'a':
        print('No change.'); return
    note = input('Reason/limits (required): ').strip()
    if len(note) < 15:
        raise SystemExit('STOP: reason must be at least 15 characters')
    if input(f'Type YES to approve {len(todo)} stories of {a.persona}: ').strip() != 'YES':
        print('No change.'); return
    for d in todo:
        record(d, 'approved', a.reviewer, note)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--persona', required=True, choices=sorted(STORIES))
    ap.add_argument('--id')
    ap.add_argument('--batch', action='store_true', help='review all not-yet-approved stories of the persona at once')
    ap.add_argument('--reviewer')
    ap.add_argument('--check-only', action='store_true')
    a = ap.parse_args()
    if a.batch:
        return batch(a)
    if not a.id:
        raise SystemExit('STOP: --id or --batch is required')
    d = STORIES[a.persona] / a.id
    if not (d / 'story.yaml').is_file():
        raise SystemExit(f'STOP: no story {a.id}')
    meta, problems, located, texts = check(d)

    print(f"=== {field(meta, 'title')} ({a.id}) layer={field(meta, 'layer')} status={field(meta, 'review_status')}")
    for k in ('short', 'long'):
        t = texts[k]
        print(f'\n--- {k}.txt ({len(re.sub(r"\\s", "", t))} 字)\n{t}')
    print('\n--- quotes in source')
    for q, i, ctx in located:
        print(f'@{i}: {ctx}')
    if problems:
        print('\nCHECK FAIL:'); [print(' -', p) for p in problems]
        raise SystemExit(1)
    print('\nCHECK PASS: every quote occurs verbatim in the source.')
    if a.check_only:
        return
    if not a.reviewer:
        raise SystemExit('STOP: --reviewer is required to record a decision')

    print('\nApproval means: the story may be told by the persona as written, and the')
    print('original paraphrase faithfully reflects the quoted record. It does not certify')
    print('anything the source does not say.')
    choice = input('Decision [a/r/q]: ').strip().lower()
    if choice not in DECISIONS:
        print('No change.'); return
    note = input('Reason/limits (required): ').strip()
    if len(note) < 15:
        raise SystemExit('STOP: reason must be at least 15 characters')
    status = DECISIONS[choice]
    print(f'\n{a.id}: {status}\nreviewer: {a.reviewer}\nreason: {note}')
    if input('Type YES to save: ').strip() != 'YES':
        print('No change.'); return

    p = d / 'story.yaml'
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    shutil.copy2(p, d / f'story.yaml.before-review-{stamp}.bak')
    text = p.read_text(encoding='utf-8')
    text = re.sub(r'^review_status:.*$', f'review_status: {status}', text, flags=re.M)
    text = re.sub(r'^reviewer:.*$', f'reviewer: {a.reviewer}', text, flags=re.M)
    text = re.sub(r'^(reviewed_at|review_note|reviewed_sha256_short|reviewed_sha256_long):.*\n', '', text, flags=re.M)
    note_q = note.replace('\\', '\\\\').replace('"', '\\"')
    text = text.rstrip('\n') + '\n' + (
        f'reviewed_at: {dt.datetime.now(dt.timezone.utc).isoformat()}\n'
        f'review_note: "{note_q}"\n'
        f'reviewed_sha256_short: {sha(d / "short.txt")}\n'
        f'reviewed_sha256_long: {sha(d / "long.txt")}\n')
    p.write_text(text, encoding='utf-8')
    print('SAVED', p)


if __name__ == '__main__':
    sys.exit(main())
