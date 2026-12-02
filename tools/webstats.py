# Návštěvnost webu sebastiancakl.cz → CRM data.json (spouští kontrola).
# python3 tools/webstats.py <crm_data.json> <odpoved.txt>
#   odpoved.txt = text stránky https://www.sebastiancakl.cz/stats/data.php (Chrome → get_page_text)
#   Souhrn je zašifrovaný veřejným klíčem; rozšifruje ho soukromý klíč z CRM (webStats.priv), ten nikam jinam nejde.
#   Zapíše data.json → web (dny, zdroje, stránky, zařízení) a webStats.state = 'ok' / 'ceka'.
import json, sys, re, base64
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

crm_f, resp_f = sys.argv[1], sys.argv[2]
crm = json.load(open(crm_f))
ws = crm.get('webStats') or {}
raw = open(resp_f, encoding='utf-8', errors='replace').read()
m = re.search(r'\{[^{}]*"ek"[^{}]*\}', raw)
try:
    if not ws.get('priv') or not m: raise ValueError('bez dat')
    r = json.loads(m.group(0))
    pk = serialization.load_pem_private_key(ws['priv'].encode(), None)
    k = pk.decrypt(base64.b64decode(r['ek']), padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None))
    w = json.loads(AESGCM(k).decrypt(base64.b64decode(r['iv']), base64.b64decode(r['ct']), None))
    assert isinstance(w.get('days'), list) and w.get('at')
except Exception as e:
    ws['state'] = 'ceka'; crm['webStats'] = ws
    json.dump(crm, open(crm_f, 'w'), ensure_ascii=False, indent=1)
    print('WEB: měření nevrátilo data (' + type(e).__name__ + ') – web v CRM beze změny'); sys.exit(0)
crm['web'] = w; ws['state'] = 'ok'; crm['webStats'] = ws
json.dump(crm, open(crm_f, 'w'), ensure_ascii=False, indent=1)
d = {x['d']: x for x in w['days']}
last = sorted(d)[-2] if len(d) > 1 else (sorted(d)[-1] if d else None)
print('WEB OK', w['at'], '| dní:', len(w['days']), '| předposlední den', last, (d[last]['v'] if last else 0), 'návštěv')
