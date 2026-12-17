#!/usr/bin/env python3
"""Fetch and normalize source snapshots for the LVRAG era personas (2026-12-15 batch).

Source rule (user decision 2026-12-15): the person's 正史 biography + the person's own works,
quoted from zh.wikisource; 维基百科 and 百度百科 are cross-check only, never quoted.

For each persona, writes into ips/<era>/<persona>/knowledge/ (git-ignored):
  sources/<source_id>.html       raw page HTML as fetched (snapshot)
  sources/source-registry.json   url, revision, sha256 of raw + normalized, fetch time
  normalized/<source_id>.zh-Hans.txt   tags stripped, footnote markers dropped, OpenCC t2s, NFC
Nothing here is a verified fact. Existing snapshots are kept unless --refetch.
Baidu: plain article page, no API, no captcha bypass: if it is blocked the source is marked
'blocked' and the user is asked for a baike.baidu.com/link?url=... share link (--baidu-url).
"""
import argparse
import datetime as dt
import hashlib
import html
import html.parser
import json
from pathlib import Path
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

import opencc

ROOT = Path(__file__).resolve().parents[1]
UA = 'LVRAG-SourceResearch/0.3 (private research; MediaWiki API)'
WS, WP = 'https://zh.wikisource.org', 'https://zh.wikipedia.org'
SJ = '史記 (維基文庫點校本)/'
JT, XT = '舊唐書 (維基文庫點校本)/', '新唐書 (維基文庫點校本)/'
ERAS = {'chunqiu': '春秋', 'zhanguo': '战国', 'three-kingdoms': '三国', 'tangshi': '唐诗', 'songci': '宋词',
        'shenhua': '神话传说', 'nihon': '日本经典'}
WPJ = 'https://ja.wikipedia.org'
AZ = 'https://www.aozora.gr.jp/cards/'
FS = '封神演義/'

# source_id -> (wikisource title, layer). layer: biography = 正史本传; works = 本人作品
PERSONAS = {
    'kongzi': dict(era='chunqiu', name='孔子', en='Confucius', aliases=['孔丘', '仲尼', '孔夫子'],
                   wikipedia='孔子', baidu='孔子',
                   ws={'shiji-kongzi-shijia': (SJ + '卷047', 'biography'),
                       **{f'lunyu-{i:02d}': (f'論語/{t}', 'works') for i, t in enumerate(
                           ['學而第一', '爲政第二', '八佾第三', '里仁第四', '公冶長第五', '雍也第六', '述而第七',
                            '泰伯第八', '子罕第九', '鄉黨第十', '先進第十一', '顏淵第十二', '子路第十三',
                            '憲問第十四', '衞靈公第十五', '季氏第十六', '陽貨第十七', '微子第十八',
                            '子張第十九', '堯曰第二十'], 1)}}),
    'sunzi': dict(era='chunqiu', name='孙子', en='Sun Tzu', aliases=['孙武', '孙长卿', '兵圣'],
                  wikipedia='孙武', baidu='孙武',
                  ws={'shiji-sunzi-liezhuan': (SJ + '卷065', 'biography'),
                      'sunzi-bingfa': ('孫子兵法', 'works')}),
    'laozi': dict(era='chunqiu', name='老子', en='Laozi', aliases=['李耳', '老聃', '太上老君'],
                  wikipedia='老子', baidu='老子',
                  ws={'shiji-laozi-liezhuan': (SJ + '卷063', 'biography'),
                      'daodejing-wangbi': ('道德經 (王弼本)', 'works')}),
    'zhuangzi': dict(era='zhanguo', name='庄子', en='Zhuangzi', aliases=['庄周', '南华真人'],
                     wikipedia='庄子', baidu='庄子',
                     ws={'shiji-laozi-liezhuan': (SJ + '卷063', 'biography'),
                         **{f'zhuangzi-{k}': (f'莊子/{t}', 'works') for k, t in [
                             ('xiaoyaoyou', '逍遙遊'), ('qiwulun', '齊物論'), ('yangshengzhu', '養生主'),
                             ('renjianshi', '人間世'), ('dechongfu', '德充符'), ('dazongshi', '大宗師'),
                             ('yingdiwang', '應帝王'), ('qiushui', '秋水'), ('zhile', '至樂')]}}),
    'libai': dict(era='tangshi', name='李白', en='Li Bai', aliases=['李太白', '青莲居士', '诗仙', '谪仙人'],
                  wikipedia='李白', baidu='李白',
                  ws={'jiutangshu-190x': ('舊唐書 (維基文庫點校本)/卷190下', 'biography'),
                      'xintangshu-202': ('新唐書 (維基文庫點校本)/卷202', 'biography'),
                      **{f'poem-{k}': (t, 'works') for k, t in [
                          ('jingyesi', '靜夜思'), ('qiangjinjiu', '將進酒 (李白)'), ('lushan-pubu', '望廬山瀑布'),
                          ('baidicheng', '早發白帝城'), ('wanglun', '贈汪倫'),
                          ('huanghelou', '黃鶴樓送孟浩然之廣陵'), ('yuexia-duzhuo', '月下獨酌四首'),
                          ('shudaonan', '蜀道難 (李白)'), ('xinglunan', '行路難 (李白)'), ('tianmenshan', '望天門山'),
                          ('jingtingshan', '獨坐敬亭山'), ('yesu-shansi', '夜宿山寺')]}}),
    'sushi': dict(era='songci', name='苏东坡', en='Su Shi', aliases=['苏轼', '苏子瞻', '东坡居士', '苏东坡'],
                  wikipedia='苏轼', baidu='苏轼',
                  ws={'songshi-338': ('宋史 (維基文庫點校本)/卷338', 'biography'),
                      **{f'work-{k}': (t, 'works') for k, t in [
                          ('niannujiao', '念奴嬌 (蘇軾)'), ('shuidiaogetou', '水調歌頭 (明月幾時有)'),
                          ('qian-chibifu', '前赤壁賦'), ('dingfengbo', '定風波 (莫聽穿林打葉聲)'),
                          ('xilinbi', '題西林壁 (蘇軾)'), ('xihu', '飲湖上初晴後雨'),
                          ('chunjiang', '惠崇春江晚景'), ('chengtiansi', '記承天寺夜遊'),
                          ('jiangchengzi', '江城子 (蘇軾)/江城子 (乙卯正月二十日夜記夢)')]}}),
    'liqingzhao': dict(era='songci', name='李清照', en='Li Qingzhao', aliases=['易安居士', '李易安'],
                       wikipedia='李清照', baidu='李清照',
                       ws={'songshi-444': ('宋史 (維基文庫點校本)/卷444', 'biography'),
                           'jinshilu-houxu': ('金石錄後序 (李清照)', 'works'),
                           **{f'ci-{k}': (t, 'works') for k, t in [
                               ('rumengling-xiting', '如夢令 (李清照)/如夢令 (常記溪亭日暮)'),
                               ('rumengling-yushu', '如夢令 (李清照)/如夢令 (昨夜雨疏風驟)'),
                               ('shengshengman', '聲聲慢 (李清照)'), ('yijianmei', '一剪梅 (李清照)'),
                               ('zuihuayin', '醉花陰 (李清照)'), ('wulingchun', '武陵春 (李清照)'),
                               ('yujiaao', '漁家傲 (李清照)'), ('wujiang', '烏江 (李清照)')]}}),
    'mengzi': dict(era='zhanguo', name='孟子', en='Mencius', aliases=['孟轲', '亚圣', '孟子舆'],
                   wikipedia='孟子', baidu='孟子',
                   ws={'shiji-mengzi-liezhuan': (SJ + '卷074', 'biography'),
                       **{f'mengzi-{i:02d}': (f'孟子/{t}', 'works') for i, t in enumerate(
                           ['梁惠王上', '梁惠王下', '公孫丑上', '公孫丑下', '滕文公上', '滕文公下', '離婁上',
                            '離婁下', '萬章上', '萬章下', '告子上', '告子下', '盡心上', '盡心下'], 1)}}),
    # 二次元/神话传说 (2026-12-16): the quotable text is the Ming novel 《封神演义》 (public domain),
    # 第十二至十四回 (哪吒出世、闹海、莲花化身). Modern films (魔童降世/魔童闹海) are out of scope.
    'nezha': dict(era='shenhua', name='哪吒', en='Nezha', aliases=['灵珠子', '李哪吒'],
                  wikipedia='哪吒', baidu='哪吒', weixin='https://baike.weixin.qq.com/v101051492.htm',
                  source_rule='《封神演义》原文 (zh.wikisource) is quotable; 维基百科 / 百度百科 cross-check only',
                  ws={f'fengshen-{n:03d}': (FS + f'卷{n:03d}', 'novel') for n in (12, 13, 14)}),
    'aobing': dict(era='shenhua', name='敖丙', en='Ao Bing', aliases=['龙三太子', '东海龙王三太子'],
                   wikipedia='敖丙', baidu='敖丙', weixin='https://baike.weixin.qq.com/v10161381.htm',
                   source_rule='《封神演义》原文 (zh.wikisource) is quotable; 维基百科 / 百度百科 cross-check only',
                   ws={f'fengshen-{n:03d}': (FS + f'卷{n:03d}', 'novel') for n in (12, 13, 14, 99)}),
    # 二次元/日本经典 (2026-12-16): quotable text = 青空文库 public-domain Japanese retellings.
    'momotaro': dict(era='nihon', name='桃太郎', en='Momotaro', aliases=['桃太郎'], lang='ja',
                  wikipedia='桃太郎', wikipedia_ja='桃太郎', baidu='桃太郎',
                  source_rule='青空文库公有领域日文原文 (楠山正雄《桃太郎》) is quotable; 维基百科（中文、日文）cross-check only',
                  ws={}, aozora={'aozora-kusuyama-momotaro': AZ + '000329/card18376.html'}),
    'kaguyahime': dict(era='nihon', name='辉夜姬', en='Princess Kaguya', aliases=['赫映姬', '竹取公主', 'かぐや姫'], lang='ja',
                  wikipedia='竹取物语', wikipedia_ja='竹取物語', baidu='辉夜姬',
                  source_rule='青空文库公有领域日文原文 (和田万吉《竹取物語》现代语译) is quotable; 维基百科（中文、日文）cross-check only',
                  ws={}, aozora={'aozora-wada-taketori': AZ + '001072/card48310.html'}),
    'urashima': dict(era='nihon', name='浦岛太郎', en='Urashima Taro', aliases=['浦岛'], lang='ja',
                  wikipedia='浦島太郎', wikipedia_ja='浦島太郎', baidu='浦岛太郎',
                  source_rule='青空文库公有领域日文原文 (楠山正雄《浦島太郎》) is quotable; 维基百科（中文、日文）cross-check only',
                  ws={}, aozora={'aozora-kusuyama-urashima': AZ + '000329/card3390.html'}),
    'issunboshi': dict(era='nihon', name='一寸法师', en='Issun-boshi', aliases=['一寸法師'], lang='ja',
                  wikipedia='一寸法師', wikipedia_ja='一寸法師', baidu='一寸法师',
                  source_rule='青空文库公有领域日文原文 (楠山正雄《一寸法師》) is quotable; 维基百科（中文、日文）cross-check only',
                  ws={}, aozora={'aozora-kusuyama-issunboshi': AZ + '000329/card43457.html'}),
    'kintaro': dict(era='nihon', name='金太郎', en='Kintaro', aliases=['坂田金时', '坂田金時'], lang='ja',
                  wikipedia='金太郎', wikipedia_ja='金太郎', baidu='金太郎',
                  source_rule='青空文库公有领域日文原文 (楠山正雄《金太郎》) is quotable; 维基百科（中文、日文）cross-check only',
                  ws={}, aozora={'aozora-kusuyama-kintaro': AZ + '000329/card18337.html'}),
    'dufu': dict(era='tangshi', name='杜甫', en='Du Fu', aliases=['杜子美', '杜少陵', '杜工部', '诗圣'],
                 wikipedia='杜甫', baidu='杜甫',
                 ws={'jiutangshu-190x': (JT + '卷190下', 'biography'), 'xintangshu-201': (XT + '卷201', 'biography'),
                     **{f'poem-{k}': (t, 'works') for k, t in [
                         ('chunwang', '春望'), ('denggao', '登高'), ('maowu', '茅屋為秋風所破歌'), ('wangyue', '望嶽 (岱宗夫如何)'),
                         ('li-guinian', '江南逢李龜年'), ('chunye-xiyu', '春夜喜雨'), ('wen-guanjun', '聞官軍收河南河北'),
                         ('shihaoli', '石壕吏'), ('shuxiang', '蜀相'), ('lvye', '旅夜書懷'), ('jueju', '絕句 (兩個黃鸝鳴翠柳)')]}}),
    'baijuyi': dict(era='tangshi', name='白居易', en='Bai Juyi', aliases=['白乐天', '香山居士', '白香山'],
                    wikipedia='白居易', baidu='白居易',
                    ws={'jiutangshu-166': (JT + '卷166', 'biography'), 'xintangshu-119': (XT + '卷119', 'biography'),
                        **{f'poem-{k}': (t, 'works') for k, t in [
                            ('guyuancao', '賦得古原草送別'), ('changhenge', '長恨歌'), ('pipaxing', '琵琶行'),
                            ('yijiangnan', '憶江南 (白居易)'), ('maitanweng', '賣炭翁'), ('guanyimai', '觀刈麥'),
                            ('qiantanghu', '錢塘湖春行'), ('mujiangyin', '暮江吟'), ('wen-liushijiu', '問劉十九')]}}),
    'lishangyin': dict(era='tangshi', name='李商隐', en='Li Shangyin', aliases=['李义山', '玉谿生', '樊南生'],
                       wikipedia='李商隐', baidu='李商隐',
                       ws={'jiutangshu-190x': (JT + '卷190下', 'biography'), 'xintangshu-203': (XT + '卷203', 'biography'),
                           **{f'poem-{k}': (t, 'works') for k, t in [
                               ('jinse', '錦瑟'), ('yeyu-jibei', '夜雨寄北'), ('wuti-xiangjian', '無題 (相見時難別亦難)'),
                               ('leyouyuan', '樂遊原 (李商隱)'), ('change', '常娥')]}}),
    'dumu': dict(era='tangshi', name='杜牧', en='Du Mu', aliases=['杜牧之', '樊川居士', '小杜'],
                 wikipedia='杜牧', baidu='杜牧',
                 ws={'jiutangshu-147': (JT + '卷147', 'biography'), 'xintangshu-166': (XT + '卷166', 'biography'),
                     **{f'work-{k}': (t, 'works') for k, t in [
                         ('qingming', '清明 (杜牧)'), ('shanxing', '山行 (杜牧)'), ('jiangnanchun', '江南春'),
                         ('boqinhuai', '泊秦淮'), ('qiuxi', '秋夕 (杜牧)'), ('epanggongfu', '阿房宮賦')]}}),
}

T2S = opencc.OpenCC('t2s')


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def sha(b):
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode('utf-8')).hexdigest()


def http(url, params=None, tries=4):
    if params:
        url += '?' + urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read(), r.geturl()
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == tries - 1:
                raise
            time.sleep(15 * (i + 1))


class Text(html.parser.HTMLParser):
    """HTML -> text; drops footnote markers, reference lists, edit links, styles, nav boxes."""
    SKIP_TAGS = {'style', 'script', 'sup'}
    SKIP_CLASSES = ('reference', 'references', 'reflist', 'mw-editsection', 'noprint', 'navbox',
                    'mw-references-wrap', 'header_notes', 'ws-noexport', 'licenseContainer')
    BLOCK = {'p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'h4', 'dd', 'dt', 'tr', 'poem'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack = [], []

    def handle_starttag(self, tag, attrs):
        if tag in ('br', 'img', 'hr', 'meta', 'link', 'wbr', 'input'):
            if tag == 'br' and not self.skipping():
                self.out.append('\n')
            return
        cls = dict(attrs).get('class') or ''
        skip = tag in self.SKIP_TAGS or any(c in cls.split() for c in self.SKIP_CLASSES) or \
            dict(attrs).get('id') in ('headerContainer', 'toc')
        self.stack.append((tag, skip))
        if tag in self.BLOCK and not self.skipping():
            self.out.append('\n')

    def handle_endtag(self, tag):
        while self.stack:
            t, _ = self.stack.pop()
            if t == tag:
                break
        if tag in self.BLOCK and not self.skipping():
            self.out.append('\n')

    def skipping(self):
        return any(s for _, s in self.stack)

    def handle_data(self, data):
        if not self.skipping():
            self.out.append(data)

    def text(self):
        t = ''.join(self.out)
        t = re.sub(r'[ \t　]+\n', '\n', t)
        t = re.sub(r'\n{3,}', '\n\n', t)
        return t.strip()


VARIANT = re.compile(r'一作「[^」]{1,20}」')
LICENSE = re.compile(r'\n[^\n]*(在全世界都属于公有领域|属于公有领域|Public domain)[\s\S]*$')


def normalize(raw_html):
    """-> (text, variant notes). Inline 校注 like 渚清一作「涛」 are cut out of the text and
    returned separately, so quotes and recitations read the base text."""
    p = Text()
    p.feed(raw_html)
    t = unicodedata.normalize('NFC', T2S.convert(p.text()))
    t = LICENSE.sub('', t)
    variants = [(m.start(), m.group()) for m in VARIANT.finditer(t)]
    return VARIANT.sub('', t).rstrip() + '\n', variants


def mw_page(base, title, variant=None):
    params = {'action': 'parse', 'format': 'json', 'formatversion': 2, 'page': title, 'redirects': 1,
              'prop': 'text|revid|displaytitle', 'disableeditsection': 1}
    if variant:
        params['variant'] = variant
    body, _ = http(base + '/w/api.php', params)
    d = json.loads(body)
    if 'error' in d:
        raise ValueError(f'{title}: {d["error"].get("info")}')
    p = d['parse']
    return p['text'], {'title': p['title'], 'revid': p.get('revid'),
                       'url': base + '/wiki/' + urllib.parse.quote(p['title'].replace(' ', '_'))}


def baidu_page(name, url=None):
    url = url or 'https://baike.baidu.com/item/' + urllib.parse.quote(name)
    body, final = http(url)
    text = body.decode('utf-8', 'replace')
    m = re.search(r'<title>(.*?)</title>', text, re.S)
    title = html.unescape(m.group(1)).strip() if m else ''
    blocked = 'wappass' in final or '百度安全验证' in text or '_百度百科' not in title
    return text, {'title': title, 'url': url, 'final_url': final, 'blocked': blocked}


class TextJa(Text):
    """Aozora / ja.wikipedia: also drops ruby readings (<rt>, <rp>) so the base text stays verbatim."""
    SKIP_TAGS = Text.SKIP_TAGS | {'rt', 'rp'}


def normalize_ja(raw_html):
    """Japanese text: NO OpenCC (it would rewrite kanji); NFC only."""
    p = TextJa()
    m = re.search(r'<div class="main_text">([\s\S]*?)<div class="bibliographical_information">', raw_html)
    p.feed(m.group(1) if m else raw_html)
    return unicodedata.normalize('NFC', p.text()).rstrip() + '\n', []


def aozora_page(card_url):
    """Card page -> the XHTML edition of the text (Shift_JIS). Returns the text page's HTML."""
    body, _ = http(card_url)
    card = body.decode('utf-8', 'replace')
    m = re.search(r'href="(\./files/[^"]+\.html)"', card)
    if not m:
        raise ValueError(f'{card_url}: no XHTML file link on the card page')
    flag = re.search(r'作品著作権フラグ[\s\S]{0,80}?<td>([^<]+)</td>', card)
    url = urllib.parse.urljoin(card_url, m.group(1))
    raw, _ = http(url)
    text = raw.decode('cp932', 'replace')
    t = re.search(r'<title>(.*?)</title>', text, re.S)
    return text, {'title': html.unescape(t.group(1)).strip() if t else '', 'url': url, 'card_url': card_url,
                  'copyright_flag': flag.group(1).strip() if flag else None}


def weixin_page(url):
    """微信百科 (baike.weixin.qq.com): the article body is in the Next.js flight data, not the HTML."""
    body, final = http(url)
    text = body.decode('utf-8', 'replace')
    m = re.search(r'<title>(.*?)</title>', text, re.S)
    return text, {'title': html.unescape(m.group(1)).strip() if m else '', 'url': url, 'final_url': final,
                  'blocked': '_ 百科' not in (m.group(1) if m else '')}


def weixin_text(raw):
    out = []

    def walk(x):
        if isinstance(x, dict):
            if x.get('type') == 'heading':
                out.append('\n## ')
            for k, v in x.items():
                if k in ('text', 'content') and isinstance(v, str):
                    out.append(v)
                else:
                    walk(v)
            if x.get('type') in ('paragraph', 'heading'):
                out.append('\n')
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for m in re.finditer(r'self\.__next_f\.push\((\[.*?\])\)</script>', raw, re.S):
        try:
            arr = json.loads(m.group(1))
            payload = arr[1]
            walk(json.loads(payload[payload.find(':') + 1:]))
        except Exception:
            continue
    t = re.sub(r'\n{3,}', '\n\n', ''.join(out))
    return unicodedata.normalize('NFC', T2S.convert(t))


def scaffold(pid, cfg, pdir):
    era_dir = pdir.parent
    era_dir.mkdir(parents=True, exist_ok=True)
    readme = era_dir / 'README.md'
    if not readme.exists():
        readme.write_text(f'# {ERAS[cfg["era"]]}\n\nLVRAG 文化人物系列：{ERAS[cfg["era"]]}。\n\n'
                          '本目录仅包含经批准的公开说明；知识库、原始资料与内部研发文档保留在本地。\n', encoding='utf-8')
    for sub in ('knowledge/sources', 'knowledge/normalized', 'knowledge/atomic', 'knowledge/evaluation',
                'knowledge/original/stories', 'private', 'persona-private'):
        (pdir / sub).mkdir(parents=True, exist_ok=True)
    gi = pdir / '.gitignore'
    if not gi.exists():
        gi.write_text('/private/\n/persona-private/\n/knowledge/\nconfidential.md\n*.confidential.md\n', encoding='utf-8')
    mf = pdir / 'manifest.yaml'
    if not mf.exists():
        mf.write_text(f'id: {pid}\nname_zh: {cfg["name"]}\nname_en: {cfg["en"]}\n'
                      f'aliases: [{", ".join(cfg["aliases"])}]\nera: {cfg["era"]}\n'
                      f'series: LVRAG {ERAS[cfg["era"]]}\nknowledge:\n  - history\n  - original\n'
                      'status: early-development\n', encoding='utf-8')


def fetch_persona(pid, cfg, refetch, baidu_url, delay, no_baidu=False):
    pdir = ROOT / 'ips' / cfg['era'] / pid
    scaffold(pid, cfg, pdir)
    kdir = pdir / 'knowledge'
    reg_path = kdir / 'sources' / 'source-registry.json'
    reg = json.loads(reg_path.read_text(encoding='utf-8')) if reg_path.exists() else {
        'schema_version': '0.2', 'ip_id': pid, 'name': cfg['name'], 'aliases': cfg['aliases'], 'era': cfg['era'],
        'created_date': dt.date.today().isoformat(),
        'source_rule': cfg.get('source_rule', '正史本传 + 本人作品 (zh.wikisource) are quotable; 维基百科 / 百度百科 cross-check only'),
        'notice': 'Snapshots are fetched and normalized, NOT fact-checked. Nothing here is a verified fact.',
        'sources': {}}
    jobs = [('wikipedia', 'encyclopedia', 'cross-check only')] + \
           ([('wikipedia-ja', 'encyclopedia', 'cross-check only')] if cfg.get('wikipedia_ja') else []) + \
           [(sid, 'folktale', 'quotable primary text (青空文库, public domain)') for sid in cfg.get('aozora', {})] + \
           [(sid, layer, 'quotable primary text') for sid, (_, layer) in cfg['ws'].items()] + \
           ([] if no_baidu else [('baidu', 'encyclopedia', 'cross-check only; not quoted (Baidu terms restrict reuse)')]) + \
           ([('weixin', 'encyclopedia', 'cross-check only; not quoted (微信百科, user-supplied link 2026-12-16)')]
            if cfg.get('weixin') else [])
    for sid, layer, usage in jobs:
        old = reg['sources'].get(sid)
        if old and old.get('status') == 'normalized' and not refetch and not (sid == 'baidu' and baidu_url):
            continue
        try:
            if sid == 'wikipedia':
                raw, meta = mw_page(WP, cfg['wikipedia'], variant='zh-cn')
            elif sid == 'wikipedia-ja':
                raw, meta = mw_page(WPJ, cfg['wikipedia_ja'])
            elif sid in cfg.get('aozora', {}):
                raw, meta = aozora_page(cfg['aozora'][sid])
            elif sid == 'weixin':
                raw, meta = weixin_page(cfg['weixin'])
            elif sid == 'baidu':
                link = kdir / 'sources' / 'baidu-link.txt'
                raw, meta = baidu_page(cfg['baidu'], baidu_url or (link.read_text().strip() if link.exists() else None))
            else:
                raw, meta = mw_page(WS, cfg['ws'][sid][0])
        except Exception as e:  # recorded, never fatal: the registry shows what is missing
            reg['sources'][sid] = {'layer': layer, 'usage': usage, 'status': 'error', 'error': str(e)[:300],
                                   'attempted_utc': now()}
            print(f'  {pid}/{sid}: ERROR {e}')
            time.sleep(delay)
            continue
        (kdir / 'sources' / f'{sid}.html').write_text(raw, encoding='utf-8')
        entry = {'layer': layer, 'usage': usage, **meta, 'fetched_utc': now(),
                 'raw_path': f'sources/{sid}.html', 'raw_sha256': sha(raw)}
        if meta.get('blocked'):
            entry['status'] = 'blocked'
            print(f'  {pid}/{sid}: BLOCKED (need a baike.baidu.com/link?url=... share link)')
        else:
            text, variants = (weixin_text(raw), []) if sid == 'weixin' else \
                normalize_ja(raw) if (sid == 'wikipedia-ja' or sid in cfg.get('aozora', {})) else normalize(raw)
            out = kdir / 'normalized' / f'{sid}.zh-Hans.txt'
            out.write_text(text, encoding='utf-8')
            entry.update(status='normalized', normalized_path=f'normalized/{sid}.zh-Hans.txt',
                         normalized_sha256=sha(text), characters=len(text),
                         variant_notes_removed=[v for _, v in variants])
            if '可以指' in text[:300]:
                entry['status'] = 'disambiguation'
            if layer == 'works' and len(text) < 40:
                entry['status'] = 'suspect_short'
            print(f'  {pid}/{sid}: {entry["status"]} {len(text)} chars  [{meta.get("title")}]')
        reg['sources'][sid] = entry
        reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        time.sleep(delay)
    reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def renormalize(pid, cfg):
    k = ROOT / 'ips' / cfg['era'] / pid / 'knowledge'
    reg_path = k / 'sources' / 'source-registry.json'
    reg = json.loads(reg_path.read_text(encoding='utf-8'))
    for sid, e in reg['sources'].items():
        if e.get('status') not in ('normalized', 'disambiguation', 'suspect_short'):
            continue
        text, variants = normalize((k / e['raw_path']).read_text(encoding='utf-8'))
        (k / 'normalized' / f'{sid}.zh-Hans.txt').write_text(text, encoding='utf-8')
        e.update(status='disambiguation' if '可以指' in text[:300] else 'normalized',
                 normalized_sha256=sha(text), characters=len(text),
                 variant_notes_removed=[v for _, v in variants], renormalized_utc=now())
    reg_path.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(pid, 'renormalized')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--persona', action='append', choices=sorted(PERSONAS), help='repeatable; default all')
    ap.add_argument('--refetch', action='store_true')
    ap.add_argument('--baidu-url', help='share link for ONE persona whose Baidu page was blocked')
    ap.add_argument('--renormalize', action='store_true', help='rebuild normalized text from saved raw HTML only')
    ap.add_argument('--no-baidu', action='store_true', help='skip Baidu (blocked by captcha for scripts)')
    ap.add_argument('--delay', type=float, default=3.0, help='seconds between requests')
    a = ap.parse_args()
    ids = a.persona or list(PERSONAS)
    if a.baidu_url and len(ids) != 1:
        ap.error('--baidu-url needs exactly one --persona')
    if a.renormalize:
        for pid in ids:
            renormalize(pid, PERSONAS[pid])
        return
    for pid in ids:
        print(pid)
        fetch_persona(pid, PERSONAS[pid], a.refetch, a.baidu_url, a.delay, a.no_baidu)


if __name__ == '__main__':
    main()
