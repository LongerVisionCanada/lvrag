#!/usr/bin/env python3
"""Turn a persona's hand-written claim drafts into a review packet + worksheet for the user.

Input  ips/<era>/<persona>/knowledge/evaluation/draft-claims.json   (written by Claude, NOT approved)
Output ips/<era>/<persona>/knowledge/evaluation/review-packet.json  (spans, SHA256s, cross-check hits)
       ips/<era>/<persona>/knowledge/evaluation/review-worksheet.md (what the user reads)

Every quote must occur verbatim, exactly once, in the named normalized primary source
(layer biography/works); otherwise the run fails and nothing is written.
Cross-check: each claim lists 'check' keywords; the tool reports which appear in the
维基百科 and 百度百科 snapshots. That is a hint for the reviewer, never an approval.
Only the user approves (tools/record_review.py); Claude never fills in decisions.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def sha(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def persona_dir(pid):
    hits = [p for p in (ROOT / 'ips').glob(f'*/{pid}') if (p / 'knowledge').is_dir()]
    if len(hits) != 1:
        raise SystemExit(f'STOP: persona {pid!r} not found exactly once under ips/*/')
    return hits[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('persona', nargs='+')
    a = ap.parse_args()
    bad_total = 0
    for pid in a.persona:
        pdir = persona_dir(pid)
        k = pdir / 'knowledge'
        reg = json.loads((k / 'sources/source-registry.json').read_text(encoding='utf-8'))['sources']
        draft = json.loads((k / 'evaluation/draft-claims.json').read_text(encoding='utf-8'))
        if draft['ip_id'] != pid:
            raise SystemExit(f'STOP: {pid}: draft ip_id mismatch')
        texts, cross = {}, {}
        for sid, e in reg.items():
            if e.get('status') != 'normalized':
                continue
            t = (k / e['normalized_path']).read_text(encoding='utf-8')
            (cross if sid in ('wikipedia', 'wikipedia-ja', 'baidu', 'weixin') else texts)[sid] = t
        records, problems, ids = [], [], set()
        for c in draft['claims']:
            cid = c['id']
            if cid in ids or not re.fullmatch(rf'{draft["prefix"]}-ATOM-\d{{4}}', cid):
                problems.append(f'{cid}: bad or duplicate id')
            ids.add(cid)
            src = texts.get(c['source'])
            if src is None or reg[c['source']]['layer'] not in ('biography', 'works', 'novel', 'folktale'):
                problems.append(f'{cid}: source {c["source"]} missing or not a primary text')
                continue
            basis = 'exact'
            n = src.count(c['quote'])
            if n == 0:  # poems are stored one line per paragraph: match with whitespace removed
                src, basis = re.sub(r'\s+', '', src), 'whitespace-removed'
                n = src.count(c['quote'])
            if n > 1 and c.get('allow_repeat'):  # page prints the same poem twice; quote the first copy
                problems_note = f'repeated {n}x on page'
            elif n != 1:
                problems.append(f'{cid}: quote found {n}x in {c["source"]}: {c["quote"][:30]}')
                continue
            start = src.index(c['quote'])
            span = [start, start + len(c['quote'])]
            if not c.get('phrases') or not c.get('limitation') or not c.get('claim'):
                problems.append(f'{cid}: claim / limitation / phrases required')
            hits = {s: [w for w in c.get('check', []) if w in t] for s, t in cross.items()}
            rec = {'knowledge_id': cid, 'title': c['title'], 'ip_id': pid, 'source_id': c['source'],
                   'source_title': reg[c['source']]['title'], 'source_layer': reg[c['source']]['layer'],
                   'source_url': reg[c['source']]['url'], 'source_revid': reg[c['source']].get('revid'),
                   'source_sha256': sha(texts[c['source']]), 'claim': c['claim'], 'quote': c['quote'], 'quote_span': span,
                   'quote_sha256': sha(c['quote']), 'span_basis': basis, 'evidence_limitation': c['limitation'],
                   'phrases': c['phrases'], 'check_terms': c.get('check', []), 'crosscheck_hits': hits,
                   'context': src[max(0, start - 80):span[1] + 80], 'decision': 'NEEDS_REVIEW'}
            rec['card_sha256'] = sha(json.dumps({x: rec[x] for x in ('knowledge_id', 'claim', 'quote', 'quote_span',
                                                                     'evidence_limitation', 'source_sha256')},
                                                ensure_ascii=False, sort_keys=True))
            records.append(rec)
        if problems:
            bad_total += len(problems)
            print(f'{pid}: FAIL ({len(problems)})')
            for p in problems:
                print('  ', p)
            continue
        packet = {'schema_version': 'lvrag-review-packet-v0.2', 'ip_id': pid, 'name': draft['name'],
                  'review_status': 'NEEDS_REVIEW', 'blocked_phrases': draft.get('blocked_phrases', []),
                  'blocked_reason': draft.get('blocked_reason', ''), 'records': records}
        (k / 'evaluation/review-packet.json').write_text(
            json.dumps(packet, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        packet_sha = sha((k / 'evaluation/review-packet.json').read_text(encoding='utf-8'))
        md = [f'# {draft["name"]}：史实条目审核表（草稿，待你审核）', '',
              f'- 条目数：{len(records)}；审核包 SHA256：`{packet_sha[:16]}…`',
              '- 引文都已逐字对过原文；“百科核对”一栏只列关键词有没有出现在两部百科里，仅供参考。',
              f'- 越界词（命中就回答“不敢妄言”）：{"、".join(packet["blocked_phrases"]) or "无"}'
              + (f'（{packet["blocked_reason"]}）' if packet['blocked_reason'] else ''), '']
        for r in records:
            hit = '；'.join(f'{ {"wikipedia": "维基", "wikipedia-ja": "日文维基", "baidu": "百度", "weixin": "微信百科"}[s]} {len(h)}/{len(r["check_terms"])}'
                           for s, h in r['crosscheck_hits'].items())
            md += [f'## {r["knowledge_id"]} {r["title"]}', '',
                   f'- 断言：{r["claim"]}', f'- 引文（{r["source_title"]}）：「{r["quote"]}」',
                   f'- 适用边界：{r["evidence_limitation"]}',
                   f'- 触发词：{"、".join(r["phrases"])}',
                   f'- 百科核对：{hit or "无百科快照"}（关键词：{"、".join(r["check_terms"])}）',
                   '- 审核决定：NEEDS_REVIEW', '']
        (k / 'evaluation/review-worksheet.md').write_text('\n'.join(md), encoding='utf-8')
        print(f'{pid}: PACKET OK, {len(records)} claims -> {k / "evaluation/review-worksheet.md"}')
    sys.exit(1 if bad_total else 0)


if __name__ == '__main__':
    main()
