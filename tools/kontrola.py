# Zápis jedné kontroly: přečtená čísla a změny -> CRM, zóny, appka. Nic si nedomýšlí, co není v zápisu, zůstane jak bylo.
#
# python3 tools/kontrola.py <crm.json> <zapis.json> <pracovni_slozka> --app <index.html CRM> [--edits edits.json] [--thumbs slozka]
#   crm.json   = data.json stažený z artefaktu CRM (skript ho nemění, výsledek je <pracovni_slozka>/crm.json)
#   index.html = stránka CRM z artefaktu (kvůli výpočtu plánu a natáčení)
#   zapis.json:
#   {"followers": {"<klient>": {"ig": "14 559", "fbo": "15 tis.", "tt": 5352}},      jen to, co bylo opravdu přečtené z profilu
#    "views": {"ig": {"<kód reelu>": "7 252"}, "fb": {"<id reelu>": "4,3 tis."}, "tt": {"<id>": "56.6K"}, "yt": {"<id>": "8,5 tis."}},
#    "items": [{"c": "<klient>", "id": "r43", "set": {"s": "vydano", "date": "2026-12-28", "links": {"ig": "..."}}},
#              {"c": "<klient>", "new": {"t": "Název", "ty": "Virální video", "s": "zpracovano", "film": false, "caption": false}}],
#    "check": [{"c": "<klient nebo prázdné>", "k": "warn|info", "t": "nadpis", "b": "text"}],
#    "noShoot": ["<klient>"]}                                                        návrh natáčení neukazovat v jeho zóně
# Výstup vypíše, co chybí přečíst, plán na 3 dny a chyby testu. Skončí chybou, když test zóny nebo hledání klíčů neprojde.
# Klíče nikdy nevypisuje.
import json, sys, os, re, base64, shutil, subprocess, threading, functools, http.server, datetime, asyncio
from zoneinfo import ZoneInfo
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

argv = sys.argv[1:]
def opt(n):
    if n not in argv: return None
    i = argv.index(n); v = argv[i + 1]; del argv[i:i + 2]; return os.path.abspath(v)
APP, EDITS, THUMBS = opt('--app'), opt('--edits'), opt('--thumbs')
CRM, ZAP, W = (os.path.abspath(x) for x in argv[:3])
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
now = datetime.datetime.now(ZoneInfo('Europe/Prague')); TD = now.strftime('%Y-%m-%d'); AT = now.isoformat(timespec='minutes')[:16] + ':00' + now.strftime('%z')[:3] + ':' + now.strftime('%z')[3:]
os.makedirs(W, exist_ok=True); THUMBS = THUMBS or os.path.join(W, 'thumbs'); os.makedirs(THUMBS, exist_ok=True)
old = json.load(open(CRM)); d = json.loads(json.dumps(old)); z = json.load(open(ZAP))
C = {c['id']: c for c in d['clients']}; O = {c['id']: c for c in old['clients']}
MES = ['leden', 'únor', 'březen', 'duben', 'květen', 'červen', 'červenec', 'srpen', 'září', 'říjen', 'listopad', 'prosinec']

def num(s):
    if isinstance(s, (int, float)): return int(s)
    s = str(s).replace('\xa0', ' ').strip(); m = re.match(r'^([\d ]+(?:[.,]\d+)?)\s*(tis\.?|mil\.?|K|M)?$', s)
    if not m: sys.exit(f'CHYBA: číslu „{s}“ nerozumím')
    return int(round(float(m[1].replace(' ', '').replace(',', '.')) * {'t': 1e3, 'K': 1e3, 'm': 1e6, 'M': 1e6, '': 1}[(m[2] or '')[:1]]))
idof = lambda u: str(u).rstrip('/').split('?')[0].rstrip('/').split('/')[-1]
def cli(x):
    if x.get('c') not in C: sys.exit(f'CHYBA: neznámý klient {x.get("c")}')
    return C[x['c']]

# 1. změny položek
for x in z.get('items') or []:
    c = cli(x)
    if x.get('new'):
        n = dict(x['new']); pre = max('abcdefghijklmnopqrstuvwxyz', key=lambda a: sum(i['id'].startswith(a) for i in c['items']))
        ids = [int(m[1]) for i in c['items'] + (d.get('removedItems') or []) if (m := re.match(pre + r'(\d{1,3})$', str(i.get('id') or '')))]
        n.setdefault('id', f'{pre}{max(ids or [0]) + 1:02d}')
        if any(i['id'] == n['id'] for i in c['items']): sys.exit(f'CHYBA: položka {n["id"]} už existuje')
        same = [i['id'] for i in c['items'] if i['t'].strip().lower() == n['t'].strip().lower()]
        if same: sys.exit(f'CHYBA: „{n["t"]}“ už v CRM je jako {same[0]}, uprav ji přes set')
        n.update(auto=True, u=AT); n.setdefault('new', True); c['items'].append(n); print('NOVÁ', c['id'], n['id'], n['t'])
    else:
        i = next((i for i in c['items'] if i['id'] == x.get('id')), None)
        if not i: sys.exit(f'CHYBA: položka {x.get("id")} u {c["id"]} není')
        s = dict(x['set']); s.pop('cnt', None)
        if s.get('links'): s['links'] = {**(i.get('links') or {}), **s['links']}
        i.update(s); i['u'] = AT; print('ZMĚNA', c['id'], i['id'], list(s))
        if i['s'] == 'vydano': i.pop('new', None)
    i = c['items'][-1] if x.get('new') else i
    if i['s'] == 'vydano' and not re.fullmatch(r'\d{4}-\d\d-\d\d', str(i.get('date') or '')): sys.exit(f'CHYBA: {i["id"]} je vydané bez data')
    if i['s'] == 'vydano' and (i.get('links') or {}).get('ig'): i.setdefault('url', i['links']['ig'])

# 2. zhlédnutí: nikdy neklesají, Instagram = igRaw minus Facebook
V = {k: {idof(a): num(b) for a, b in (z.get('views') or {}).get(k, {}).items()} for k in ('ig', 'fb', 'tt', 'yt')}
SRC = {'ig': V['ig'], 'fbo': V['fb'], 'fbp': V['fb'], 'tt': V['tt'], 'yt': V['yt']}; used = set()
for c in C.values():
    for i in c['items']:
        l = i.get('links') or {}
        if i['s'] != 'vydano' or not l: continue
        o = i.get('views') or {}; v = dict(o)
        for k, u in l.items():
            x = SRC.get(k, {}).get(idof(u)); kk = 'igRaw' if k == 'ig' else k
            if x is not None: v[kk] = max(x, v.get(kk) or 0); used.add(idof(u))
        if 'igRaw' in v: v['ig'] = max(0, v['igRaw'] - (v.get('fbo' if 'fbo' in l else 'fbp') or 0))
        if v != o: i['views'] = v; i['u'] = AT

# 3. sledující a součty měsíce
F = z.get('followers') or {}; miss = []
for c in C.values():
    st = c.get('stats') or {}
    for n in st.get('nets') or []:
        r = (F.get(c['id']) or {}).get(n['k'])
        if r is None: miss.append(f"{c['id']} {n['k']}"); continue
        v, a = num(r), n.get('followers')
        if a and a - v > max(15, a * .03) and not n.get('folOk'): miss.append(f"{c['id']} {n['k']}: přečteno {v}, minule {a} – velký propad, ověř profil znovu (skutečný propad = folOk u sítě)"); continue
        n['followers'], n['folAt'] = v, TD
        if isinstance(r, str) and re.search(r'tis|mil|K|M', r) and n['k'] != 'ig': n['approx'] = True
        P = c.setdefault('fol', {}).setdefault('pts', {}).setdefault(n['k'], []); P[:] = [q for q in P if q[0] < TD] + [[TD, v]]
    m = TD[:7]
    if st.get('kind') == 'reels' and st.get('monthName') != MES[int(m[5:]) - 1]:  # nový měsíc
        st['prevName'], st['monthName'] = st.get('monthName'), MES[int(m[5:]) - 1]
        for n in st['nets']: n['views'] = [0, (n.get('views') or [0])[0]]; n['posts'] = [0, (n.get('posts') or [0])[0]]
    if st: st['through'] = now.day
    if st.get('source'): st['source'] = re.sub(r'stav k \d+\. \d+\.', f'stav k {now.day}. {now.month}.', st['source'])
    dec = [i for i in c['items'] if i['s'] == 'vydano' and (i.get('date') or '')[:7] == m and i.get('views')]
    for n in st.get('nets') or []:
        a = [i['views'][n['k']] for i in dec if n['k'] in i['views']]; e = ((st.get('plus') or {}).get(m) or {}).get(n['k']) or [0, 0]
        n['views'] = [sum(a) + e[0]] + list(n.get('views') or [0, 0])[1:]; n['posts'] = [len(a) + e[1]] + list(n.get('posts') or [0, 0])[1:]
    if 'top' in st: st['top'] = [{'t': i['t'], 'date': i['date'], 'url': i.get('url') or (i.get('links') or {}).get('ig'), 'views': {k: v for k, v in i['views'].items() if k != 'igRaw'}} for i in sorted(dec, key=lambda i: -sum(v for k, v in i['views'].items() if k != 'igRaw'))]

# 4. denní snímek
snap = d.setdefault('snap', {}); days = sorted(k for k in snap if re.fullmatch(r'\d{4}-\d\d-\d\d', k))
s = json.loads(json.dumps(snap.get(TD) or (snap[days[-1]] if days else {})))
for cid, c in C.items():
    q = s.setdefault(cid, {}); q['igAgg'] = True; q['followers'] = {n['k']: n['followers'] for n in (c.get('stats') or {}).get('nets') or [] if isinstance(n.get('followers'), (int, float))}
    for i in c['items']:
        for k, u in (i.get('links') or {}).items():
            kk = 'igRaw' if k == 'ig' else k
            if i['s'] == 'vydano' and kk in (i.get('views') or {}): q.setdefault('views', {}).setdefault(kk, {})[idof(u)] = i['views'][kk]
snap[TD] = s; d['today'] = TD
if z.get('check') is not None: d['check'] = {'at': AT, 'items': [{'c': x.get('c') or '', 'k': x.get('k') or 'info', 't': x['t'], 'b': x.get('b') or ''} for x in z['check']]}
else: d['check']['at'] = AT
OUT = os.path.join(W, 'crm.json'); json.dump(d, open(OUT, 'w'), ensure_ascii=False)

# 5. plán a natáčení spočítá sama appka
def serve(root):
    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    h = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(H, directory=root)); threading.Thread(target=h.serve_forever, daemon=True).start(); return h
PLAN = """()=>{const I=d=>d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
return {plan:clients().map(c=>({c:c.name,ok:cover(c).ok,n:cover(c).n,rows:plan(c,2).weeks.flatMap(w=>w.rows).map(r=>[I(r.date),r.kind,r.label,r.it?r.it.id+' '+r.it.t:'—',r.it?r.it.s:'',r.it&&r.it.s!=='vydano'&&r.it.caption===false?'bez popisku':''])})),
shoot:shootPlan().map(s=>({c:s.c.id,date:I(s.date),status:s.status}))};}"""
async def page(b, url, dark=False):
    from playwright.async_api import async_playwright  # noqa: F401
    pg = await (await b.new_context(viewport={'width': 390 if dark else 1440, 'height': 860}, color_scheme='dark', timezone_id='Europe/Prague', locale='cs-CZ')).new_page()
    e = []; pg.on('pageerror', lambda x: e.append(str(x)[:200])); await pg.goto(url); await pg.wait_for_timeout(4000); return pg, e
async def app():
    from playwright.async_api import async_playwright
    S = os.path.join(W, 'srv'); os.makedirs(S, exist_ok=True); shutil.copy(APP, S + '/index.html'); shutil.copy(OUT, S + '/data.json'); h = serve(S)
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg, e = await page(b, f'http://127.0.0.1:{h.server_port}/'); r = await pg.evaluate(PLAN); await pg.screenshot(path=W + '/prehled.png', full_page=True); await b.close()
    h.shutdown(); return r, e
r, err = asyncio.run(app()); print('APPKA chyby:', err)
lim = (now + datetime.timedelta(days=3)).strftime('%Y-%m-%d')
for p in r['plan']: print(f"  {p['c']} [{p['ok']}/{p['n']}] " + ' ; '.join(' '.join(x for x in q if x) for q in p['rows'] if q[0] <= lim))

# 6. zóny
K = lambda s: base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)); ZD = os.path.join(W, 'zones'); shutil.rmtree(ZD, ignore_errors=True)
keep = lambda i: {k: v for k, v in i.items() if k != 'fixed'}
for c in d['clients']:
    b = open(os.path.join(REPO, c['web']['slug'], 'data.enc'), 'rb').read(); zz = json.loads(AESGCM(K(c['web']['key'])).decrypt(b[:12], b[12:], None)); zc = zz['clients'][0]
    zi = [i['id'] for i in zc['items']]; hidden = {i['id'] for i in O[c['id']]['items']} - set(zi); B = {i['id']: i for i in c['items']}
    zc['items'] = [keep(B[i['id']]) if i['id'] in B else i for i in zc['items']] + [keep(B[x]) for x in B if x not in zi and x not in hidden]
    zc['stats'] = c['stats']; zc['bill'] = c['bill']; zz['today'] = TD; zz['check'] = {'at': AT, 'items': []}
    new = [{'c': s['c'], 'date': s['date'], 'status': 'navrh', 'note': '', 'time': '', 'from': '', 'u': ''} for s in r['shoot'] if s['c'] == c['id'] and c['id'] not in (z.get('noShoot') or [])]
    if [(x['c'], x['date']) for x in zz.get('shootNext') or []] != [(x['c'], x['date']) for x in new]: print('  natáčení v zóně', c['id'], [x['date'] for x in zz.get('shootNext') or []], '->', [x['date'] for x in new]); zz['shootNext'] = new
    os.makedirs(os.path.join(ZD, c['id'])); json.dump(zz, open(os.path.join(ZD, c['id'], 'data.json'), 'w'), ensure_ascii=False)
u = subprocess.run([sys.executable, os.path.join(REPO, 'tools', 'update.py'), OUT, ZD, THUMBS, '--precteno'] + (['--edits', EDITS] if EDITS else []), capture_output=True, text=True, cwd=REPO)
print(u.stdout.strip()); shutil.rmtree(os.path.join(REPO, 'tools', '__pycache__'), ignore_errors=True)
if u.returncode: sys.exit('CHYBA update.py: ' + u.stderr[-600:])

# 7. zkouška zón a appky, klíče v repozitáři
d = json.load(open(OUT)); bad = list(err)
async def zones():
    from playwright.async_api import async_playwright
    h = serve(REPO); L = [(c['id'], c['web']['slug'], c['web']['key']) for c in d['clients']] + [('appka', d['webAdmin']['slug'], d['webAdmin']['key'])]
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for n, slug, key in L:
            pg, e = await page(b, f'http://127.0.0.1:{h.server_port}/{slug}/#{key}', True); t = (await pg.evaluate('document.body.innerText')).strip(); await pg.screenshot(path=f'{W}/z_{n}.png', full_page=True)
            ok = not e and len(t) > 200; print('  zóna', n, 'OK' if ok else 'CHYBA', e or ''); ok or bad.append(n)
        await b.close()
    h.shutdown()
asyncio.run(zones())
ks = [c['web']['key'] for c in d['clients']] + [d['webAdmin']['key'], (d.get('webStats') or {}).get('key') or ''] + [l for l in ((d.get('webStats') or {}).get('priv') or '').splitlines() if len(l) > 30 and '---' not in l]
leak = sum(1 for a, _, fs in os.walk(REPO) if '.git' not in a.split(os.sep) for f in fs for k in ks if k and k.encode() in open(os.path.join(a, f), 'rb').read()); print('klíče v repozitáři:', leak)
unk = [k for m in V.values() for k in m if k not in used]
print('NEZNÁMÉ příspěvky (nejsou v CRM, zjisti proč):', unk or 'žádné'); print('NEPŘEČTENO:', '; '.join(miss) or 'nic, všechny sítě jsou z dneška')
if bad or leak: sys.exit('CHYBA: nenahrávat, nejdřív opravit')
print('HOTOVO', AT, '– do artefaktu CRM nahraj', OUT)
