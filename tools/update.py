# Aktualizace webu klientských zón (spouští ji automatická kontrola CRM).
# python3 tools/update.py <crm_data.json> <zony_dir> [thumbs_dir] [strat_dir] [--edits edits.json]
#   zony_dir/<idKlienta>/data.json  = data zóny (stejná jako v artefaktu zóny)
#   thumbs_dir/<id>.webp            = nové náhledovky (vydaná videa jako .webp, nevydaná zašifrovaně jako .enc)
#   strat_dir/<idKlienta>/strategie.pdf + p1.png… = nová strategie (zašifruje se, jen když v repu chybí)
#   --edits edits.json = dokument crm/edits z databáze CRM (Sebastiánovy ruční úpravy); jde jen do jeho appky
# Sebastiánova appka (celé CRM jen na čtení) = složka webAdmin.slug, data šifrovaná klíčem webAdmin.key.
# Klíče jsou jen v CRM (clients[].web.key, webAdmin.key), do repozitáře se nikdy nedostanou.
import json, os, sys, base64, shutil, re, datetime
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
argv = sys.argv[1:]; edits_f = None
VERIFIED = '--precteno' in argv  # tools/kontrola.py: sledující jsou z tohohle běhu přečtené přímo z profilů, pojistka na ně nesahá
if VERIFIED: argv.remove('--precteno')
if '--edits' in argv: i = argv.index('--edits'); edits_f = argv[i + 1]; del argv[i:i + 2]
crm = json.load(open(argv[0])); zones = argv[1]
thumbs = argv[2] if len(argv) > 2 else None
strat = argv[3] if len(argv) > 3 else None

EDITS = {}
if edits_f and os.path.exists(edits_f):
    try:
        EDITS = json.load(open(edits_f)); EDITS = EDITS if isinstance(EDITS, dict) else {}
    except Exception: EDITS = {}

def key(s): k = base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)); assert len(k) == 32; return k
def enc(k, b): iv = os.urandom(12); return iv + AESGCM(k).encrypt(iv, b, None)
def dec(k, b): return AESGCM(k).decrypt(b[:12], b[12:], None)

# Náhledovky: vydaná videa leží na webu jako obyčejné thumbs/<id>.webp (obálka je stejně veřejná na Instagramu),
# nevydaná (natočeno, zpracováno…) jen zašifrovaná thumbs/<id>.enc klíčem dané složky. Appka si je po načtení
# rozšifruje sama. Zdroj obrázku: thumbs_dir, obyčejné .webp v repu, nebo už zašifrované .enc v repu.
KEYS = {}  # cesta složky v repu -> klíč
def thumb_src(base):
    if thumbs:
        s = os.path.join(thumbs, base + '.webp')
        if os.path.exists(s): return open(s, 'rb').read()
    for d in KEYS:
        s = os.path.join(d, 'thumbs', base + '.webp')
        if os.path.exists(s): return open(s, 'rb').read()
    for d, k in KEYS.items():
        s = os.path.join(d, 'thumbs', base + '.enc')
        if os.path.exists(s):
            try: return dec(k, open(s, 'rb').read())
            except Exception: pass
    return None
def place_thumbs(items, d, k):
    for it in items:
        t = it.get('thumb')
        if not t or not isinstance(t, str) or t.startswith(('data:', 'http')): continue
        base = re.sub(r'\.(webp|enc)$', '', os.path.basename(t))
        if not re.fullmatch(r'[A-Za-z0-9_-]+', base): it.pop('thumb', None); continue
        pub = it.get('s') == 'vydano'
        rel = 'thumbs/' + base + ('.webp' if pub else '.enc'); out = os.path.join(d, rel)
        if not os.path.exists(out):
            b = thumb_src(base)
            if b is None or b[:4] != b'RIFF' or b[8:12] != b'WEBP':
                it.pop('thumb', None); continue
            os.makedirs(os.path.join(d, 'thumbs'), exist_ok=True)
            open(out, 'wb').write(b if pub else enc(k, b))
        it['thumb'] = rel
def place_pic(c, d):
    # profilovka klienta (obrázek ze sítí, veřejný) – avatars/<id>.webp v každé složce, kde se klient zobrazuje
    p = c.get('pic')
    if not p: return
    if not isinstance(p, str) or not re.fullmatch(r'avatars/[a-z0-9_-]+\.webp', p): c.pop('pic', None); return
    out = os.path.join(d, p)
    if not os.path.exists(out):
        src = [os.path.join(x, p) for x in KEYS if os.path.exists(os.path.join(x, p))]
        if thumbs and os.path.exists(os.path.join(thumbs, os.path.basename(p))): src.insert(0, os.path.join(thumbs, os.path.basename(p)))
        if not src: c.pop('pic', None); return
        os.makedirs(os.path.dirname(out), exist_ok=True); shutil.copy(src[0], out)

for c in crm['clients']:
    w = c.get('web')
    if w and re.fullmatch(r'[a-z0-9-]+', w.get('slug', '')): KEYS[os.path.join(ROOT, w['slug'])] = key(w['key'])
_wa = crm.get('webAdmin')
if _wa and re.fullmatch(r'[a-z0-9-]+', _wa.get('slug', '')): KEYS[os.path.join(ROOT, _wa['slug'])] = key(_wa['key'])

# Historie sledujících pro graf v zóně a v CRM: clients[].fol = {from, note, pts: {síť: [[den, počet], …]}}.
# Každý běh spojí historii z CRM a ze zóny a přidá dnešní stav ze stats.nets[].followers. Bod se přidá, když se číslo
# od posledního bodu změnilo, nebo když má síť folAt = den, kdy bylo číslo opravdu přečtené ze sítě.
# Doplněná historie se zapíše zpátky do <crm_data.json>, aby ji artefakt CRM měl taky.
FOLN = 0
def day_ok(x): return isinstance(x, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', x)
def slim(p): return [x for i, x in enumerate(p) if not (0 < i < len(p) - 1 and p[i - 1][1] == x[1] == p[i + 1][1])]
def merge_fol(c, zd, k):
    global FOLN
    f = c.get('fol') if isinstance(c.get('fol'), dict) else None; old = None
    try:
        b = open(os.path.join(zd, 'data.enc'), 'rb').read(); old = json.loads(dec(k, b))['clients'][0].get('fol')
    except Exception: pass
    pts = {}
    for src in (old, f):  # CRM má přednost před zónou
        for n, a in ((src or {}).get('pts') or {}).items():
            for x in a or []:
                if len(x) == 2 and day_ok(x[0]) and isinstance(x[1], (int, float)): pts.setdefault(n, {})[x[0]] = x[1]
    today = datetime.datetime.now(datetime.timezone.utc).astimezone(TZ).strftime('%Y-%m-%d')
    for n in (c.get('stats') or {}).get('nets') or []:
        v, at = n.get('followers'), n.get('folAt'); p = pts.setdefault(n.get('k'), {})
        if not isinstance(v, (int, float)): continue
        last = max(p) if p else None
        read = day_ok(at) and at <= today and (last is None or at > last)
        if last is None or p[last] != v: p[at if read else max(today, last or today)] = v
        elif read: p[at] = v
    pts = {n: slim([[d2, p[d2]] for d2 in sorted(p)]) for n, p in pts.items() if p}
    if not pts: return
    base = f or old or {}; new = {'from': base.get('from') or min(p[0][0] for p in pts.values()), 'pts': pts}
    if base.get('note'): new['note'] = base['note']
    if new != f: FOLN += 1
    c['fol'] = new
# Pojistka proti starým číslům (28. 12. 2026: kontrola vrátila Lukášovi na TikTok 4 199 místo 5 044).
# Srovná data z CRM s tím, co je teď v zóně na webu:
#  - sledující: skok dolů o víc než 3 % (a víc než 15), nebo návrat na číslo, které tu už jednou bylo = opsané staré číslo, zůstane poslední správné
#    totéž platí pro číslo bez folAt nebo se starším folAt, než má zóna (Suna 376 místo 366): číslo bez dne přečtení se nebere;
#    (opravdový propad potvrď polem folOk: true u sítě);
#  - počítadla zhlédnutí u vydaných příspěvků nikdy neklesají, nižší číslo se nahradí vyšším;
#  - Instagram = igRaw minus Facebook; měsíční součty se vždy spočítají z položek a minulý měsíc je zmrazený.
MES = ['leden', 'únor', 'březen', 'duben', 'květen', 'červen', 'červenec', 'srpen', 'září', 'říjen', 'listopad', 'prosinec']
FIXED = []
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)
# Součty za měsíc (stats.nets[].views/posts) se VŽDY počítají z vydaných položek za skutečný měsíc v Praze, ať je v datech cokoli.
# 1. 1. 2027 zůstala Zdeňkovi a Suně v lednu prosincová čísla a byly v nich i cizí reely (54 712 na Instagramu místo 13 000).
def month_stats(c):
    st = c.get('stats') or {}
    if st.get('kind') != 'reels': return
    t = datetime.datetime.now(datetime.timezone.utc).astimezone(TZ); m = t.strftime('%Y-%m'); p = t.replace(day=1) - datetime.timedelta(days=1); pm = p.strftime('%Y-%m')
    same = st.get('monthName') == MES[t.month - 1]; old = json.dumps(st, sort_keys=True); st.pop('plus', None)
    V = lambda mm: [i for i in c.get('items') or [] if i.get('s') == 'vydano' and str(i.get('date') or '')[:7] == mm and i.get('views')]
    now, last = V(m), V(pm)
    for n in st.get('nets') or []:
        if not n.get('views'): continue
        f = n.get('k'); a = [i['views'][f] for i in now if num(i['views'].get(f))]; b = [i['views'][f] for i in last if num(i['views'].get(f))]
        if last: pv, pp = sum(b), len(b)
        elif same: pv, pp = (list(n['views']) + [0, 0])[1], (list(n.get('posts') or []) + [0, 0])[1]
        else: pv = pp = 0
        q = [sum(a), pv]
        if q != n['views']: FIXED.append(f"{c['id']} {f} měsíc {st.get('monthName')} {n['views']} -> {MES[t.month - 1]} {q}")
        n['views'], n['posts'] = q, [len(a), pp]
    at = str((crm.get('check') or {}).get('at') or '')
    st.update(monthName=MES[t.month - 1], prevName=MES[p.month - 1], through=int(at[8:10]) if at[:7] == m else t.day, source='Zhlédnutí videí vydaných v daném měsíci podle počítadel přímo na sítích. Čerstvá videa ještě nabírají.')
    if st.get('top'): st['top'] = [{'t': i.get('t'), 'date': i['date'], 'url': i.get('url') or (i.get('links') or {}).get('ig'), 'views': {f: x for f, x in i['views'].items() if f != 'igRaw'}} for i in sorted(now, key=lambda i: -sum(x for f, x in i['views'].items() if f != 'igRaw' and num(x)))[:5]]
    if json.dumps(st, sort_keys=True) != old: global MST; MST += 1
MST = 0
def guard(c, zd, k):
    try:
        b = open(os.path.join(zd, 'data.enc'), 'rb').read(); z = json.loads(dec(k, b))['clients'][0]
    except Exception: month_stats(c); return
    n0 = len(FIXED); st, zs = c.get('stats') or {}, z.get('stats') or {}; zn = {n.get('k'): n for n in zs.get('nets') or []}
    for n in st.get('nets') or []:
        o = zn.get(n.get('k')) or {}; a, v = o.get('followers'), n.get('followers')
        seen = {x[1] for y in (c, z) for x in (((y.get('fol') or {}).get('pts') or {}).get(n.get('k')) or []) if x[0] < str(o.get('folAt') or '9')}
        old = num(a) and num(v) and (a - v > max(15, a * .03) or (a - v > 5 and v in seen) or (v != a and day_ok(o.get('folAt')) and not (day_ok(n.get('folAt')) and n['folAt'] >= o['folAt'])))
        if num(a) and a and (not num(v) or (old and not n.get('folOk') and not (VERIFIED and n.get('folAt') == str(crm.get('today'))))):
            FIXED.append(f"{c['id']} {n.get('k')} sledující {v} -> {a}"); n['followers'] = a; n.pop('folAt', None)
            if o.get('folAt'): n['folAt'] = o['folAt']
            day = n.get('folAt') or ''
            pts = ((c.get('fol') or {}).get('pts') or {}).get(n.get('k'))
            if pts: pts[:] = [x for x in pts if not (x[0] >= day and x[1] == v)] + ([[day, a]] if day_ok(day) and not any(x[0] == day and x[1] != v for x in pts) else []); pts.sort()
    zi = {i.get('id'): i for i in z.get('items') or []}
    for i in c.get('items') or []:
        o = (zi.get(i.get('id')) or {}).get('views') or {}
        if i.get('s') != 'vydano' or not (o or i.get('views')): continue
        v = dict(i.get('views') or {}); low = [f for f in ('igRaw', 'fbo', 'fbp', 'tt', 'yt') if num(o.get(f)) and o[f] > (v.get(f) or 0)]
        for f in low: v[f] = o[f]
        if num(v.get('igRaw')): v['ig'] = max(0, v['igRaw'] - (v.get('fbo' if 'fbo' in (i.get('links') or {}) else 'fbp') or 0))
        if v != (i.get('views') or {}): i['views'] = v; FIXED.append(f"{c['id']} {i['id']} zhlédnutí {','.join(low) or 'ig'}")
    month_stats(c)
    # poslední denní snímek (snap) srovnat se stejnými čísly
    days = sorted(x for x in crm.get('snap') or {} if day_ok(x))
    s = (crm['snap'][days[-1]].get(c['id']) if days else None)
    if isinstance(s, dict) and len(FIXED) > n0:
        s['followers'] = {n['k']: n['followers'] for n in st.get('nets') or [] if num(n.get('followers'))}
        for i in c.get('items') or []:
            for f, u in (i.get('links') or {}).items():
                f2 = 'igRaw' if f == 'ig' else f; x = (i.get('views') or {}).get(f2)
                if i.get('s') == 'vydano' and num(x): s.setdefault('views', {}).setdefault(f2, {})[str(u).rstrip('/').split('/')[-1]] = x
def apply_guard(c, zc):  # opravená čísla i do dat zóny
    if c.get('stats'): zc['stats'] = json.loads(json.dumps(c['stats']))
    V = {i.get('id'): i['views'] for i in c.get('items') or [] if i.get('views') and i.get('s') == 'vydano'}
    for i in zc.get('items') or []:
        if i.get('id') in V: i['views'] = dict(V[i['id']])
try:
    from zoneinfo import ZoneInfo; TZ = ZoneInfo('Europe/Prague')
except Exception: TZ = datetime.timezone(datetime.timedelta(hours=1))

done = []
for c in crm['clients']:
    w = c.get('web')
    src = os.path.join(zones, c['id'], 'data.json')
    if not w or not os.path.exists(src): continue
    slug = w['slug']; assert re.fullmatch(r'[a-z0-9-]+', slug)
    zd = os.path.join(ROOT, slug)
    if not os.path.exists(os.path.join(zd, 'index.html')):
        print('SKIP', c['id'], '– zóna na webu ještě není postavená'); continue
    k = key(w['key'])
    d = json.load(open(src))
    assert [x['id'] for x in d['clients']] == [c['id']], 'zóna smí obsahovat jen svého klienta'
    for f in ('web', 'zoneUrl', 'zoneUrlClaude', 'refBy', 'refActive', 'refEnd', 'statsMc', 'note', 'drive', 'mats'): d['clients'][0].pop(f, None)
    for f in ('slots', 'filmPW', 'scope'):  # rozvrh vydávání je v zóně vždy stejný jako v CRM
        if c.get(f) is not None: d['clients'][0][f] = c[f]
    # fakturace v zóně je vždy stejná jako v CRM (QR platba, den vystavení, paušál i Sebastiánova ruční úprava částky);
    # odměna za stažení (bill.perf, Suna): počet stažení z faktury v appce (inv[klíč].dl) se přepíše do bill.dl[měsíc]
    if isinstance(c.get('bill'), dict):
        if (c['bill'].get('perf') or {}).get('download'):
            dl = dict(c['bill'].get('dl') or {})
            for sr in (crm.get('invMarks') or {}, EDITS.get('inv') or {}):
                for k3, v3 in sr.items():
                    if k3.startswith(c['id'] + '|') and isinstance(v3, dict) and isinstance(v3.get('dl'), (int, float)) and not isinstance(v3['dl'], bool): dl[k3.split('|')[1]] = int(v3['dl'])
            if dl: c['bill']['dl'] = dl
        zb = dict(c['bill']); am = ((EDITS.get('bill') or {}).get(c['id']) or {}).get('amount')
        if isinstance(am, (int, float)): zb['amount'] = am
        d['clients'][0]['bill'] = zb
    guard(c, zd, k); apply_guard(c, d['clients'][0])
    merge_fol(c, zd, k)
    for f in ('pic', 'vy', 'fol'):  # z CRM (kontrola je do dat zóny dávat nemusí)
        if c.get(f) is not None: d['clients'][0][f] = c[f]
    # pauza klienta jde do zóny vždy podle CRM (bez interní poznámky); zrušená v CRM = zrušená i v zóně
    if isinstance(c.get('pause'), dict): d['clients'][0]['pause'] = {k: v for k, v in c['pause'].items() if k in ('from', 'to')}
    else: d['clients'][0].pop('pause', None)
    # „počítá se do týdne“ (cnt) platí podle CRM a Sebastiánových ručních úprav, aby klient viděl stejný plán
    ce = {i['id']: i['cnt'] for i in c.get('items', []) if isinstance(i.get('cnt'), bool)}
    ce.update({k2: v['cnt'] for k2, v in (EDITS.get('items') or {}).items() if isinstance(v, dict) and isinstance(v.get('cnt'), bool)})
    for i in d['clients'][0].get('items', []):
        if i.get('id') in ce: i['cnt'] = ce[i['id']]
    place_pic(d['clients'][0], zd)
    place_thumbs(d['clients'][0].get('items', []), zd, k)
    open(os.path.join(zd, 'data.enc'), 'wb').write(enc(k, json.dumps(d, ensure_ascii=False).encode()))
    st = d['clients'][0].get('strategy')
    if st and strat:
        for p in [st.get('file', 'strategie.pdf')] + list(st.get('pages', [])):
            out = os.path.join(zd, re.sub(r'\.(pdf|png)$', '.enc', p))
            s = os.path.join(strat, c['id'], os.path.basename(p))
            if not os.path.exists(out) and os.path.exists(s):
                os.makedirs(os.path.dirname(out), exist_ok=True); open(out, 'wb').write(enc(k, open(s, 'rb').read()))
    # termín natáčení pro kartu v zóně (appka ho po kliknutí zapíše hned, tady se srovná s CRM)
    sn = [s for s in d.get('shootNext', []) if s.get('c') == c['id'] and s.get('status') in ('ok', 'ask')]
    za = {'c': c['id'], 'state': 'none'}
    if sn:
        s = sn[0]; za = {'c': c['id'], 'state': s['status'], 'date': s['date'], 'time': s.get('time', ''), 'note': s.get('note', ''), 'from': s.get('from', ''), 'u': s.get('u', '')}
    cz = d['clients'][0]
    if cz.get('order'): za['order'] = {'ids': cz['order'], 'u': cz.get('orderU', ''), 'by': cz.get('orderBy', '')}
    ap = os.path.join(zd, 'ask.enc'); same = False
    if os.path.exists(ap):
        try:
            b = open(ap, 'rb').read(); old = json.loads(AESGCM(k).decrypt(b[:12], b[12:], None))
            same = all(old.get(f, '') == za.get(f, '') for f in ('state', 'date', 'time', 'note', 'from', 'order'))
        except Exception: same = False
    if not same and not (za['state'] == 'none' and not za.get('order') and not os.path.exists(ap)):
        za['at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        open(ap, 'wb').write(enc(k, json.dumps(za, ensure_ascii=False).encode()))
    done.append(slug)
if FIXED: print('POZOR, vrácená stará nebo nesedící čísla opravena:', '; '.join(FIXED))
if FOLN or FIXED or MST:
    json.dump(crm, open(argv[0], 'w'), ensure_ascii=False)
    print('SLEDUJÍCÍ: doplněná historie u', FOLN, 'klientů, opravy', len(FIXED), '– zapsáno do', argv[0], '– do artefaktu CRM nahraj tenhle soubor')
wa = crm.get('webAdmin')
if wa and re.fullmatch(r'[a-z0-9-]+', wa.get('slug', '')) and os.path.exists(os.path.join(ROOT, wa['slug'], 'index.html')):
    ad = os.path.join(ROOT, wa['slug']); k = key(wa['key'])
    ed = {}
    if edits_f and os.path.exists(edits_f):
        try:
            ed = json.load(open(edits_f))
            if not isinstance(ed, dict): ed = {}
        except Exception: ed = {}
    import copy
    blob = copy.deepcopy(crm)
    if isinstance(blob.get('webStats'), dict): blob['webStats'] = {k2: v for k2, v in blob['webStats'].items() if k2 not in ('key', 'priv')}  # klíč k měření webu jen v CRM
    for c in blob['clients']: place_pic(c, ad); place_thumbs(c.get('items', []), ad, k)
    blob['_edits'] = ed; blob['_stamp'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    open(os.path.join(ad, 'data.enc'), 'wb').write(enc(k, json.dumps(blob, ensure_ascii=False).encode()))
    done.append(wa['slug'] + ' (appka)')
print('OK', ' '.join(done))
