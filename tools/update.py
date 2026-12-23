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
if FOLN:
    json.dump(crm, open(argv[0], 'w'), ensure_ascii=False)
    print('SLEDUJÍCÍ: doplněná historie u', FOLN, 'klientů, zapsáno do', argv[0], '– do artefaktu CRM nahraj tenhle soubor')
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
