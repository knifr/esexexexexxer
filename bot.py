import asyncio, base64, hashlib, hmac, json, math, os, random, re, secrets, time
from collections import deque
from urllib.parse import parse_qsl
from aiohttp import web, ClientSession, FormData

E = os.environ; G = 256; PORT = int(E.get('PORT', 3000)); HERE = os.path.dirname(os.path.abspath(__file__))
DATA = E.get('DATA_DIR') or os.path.join(HERE, 'data'); FILE = os.path.join(DATA, 'state.json')
BOT = E.get('BOT_TOKEN', ''); ADMIN = E.get('ADMIN_TOKEN', '')
MIN = int(E.get('MIN_MEMBERS', 10)); START = int(E.get('START_CELLS', 30)); GRACE = float(E.get('GRACE_HOURS', 24)) * 36e5
WALL = E.get('SOLO_PAYWALL') != '0'; MAXLV = 5
CD = dict(pencil=4, brush=9, spray=7, bucket=15, tnt=40)
PRICE = dict(brush=1000, spray=1000, bucket=1000, tnt=1000)
STARS = dict(brush=15, spray=25, bucket=50, tnt=75)
NAMES = dict(brush='Кисть', spray='Спрей', bucket='Заливка', tnt='Динамит')
PAL = [tuple(int(h[i:i+2], 16) for i in (1, 3, 5)) for h in '#ffffff #e4e4e4 #888888 #222222 #ffa7d1 #e50000 #e59500 #a06a42 #e5d900 #94e044 #02be01 #00d3dd #0083c7 #0000ea #cf6ee4 #820080 #ff4500 #ffb470 #6d482f #00756f #3690ea #515252 #ff99aa #b9f0ff'.split()]

cells = bytearray(G * G); owner_at = [0] * (G * G)
players, clans = {}, {}; conns = {}; codes = {}
S = dict(next_clan=1, rank_dirty=True, bot_name='', http=None)
now = lambda: int(time.time() * 1000)
rid = lambda: secrets.token_hex(8)
isint = lambda v: type(v) is int
b64 = lambda b: base64.b64encode(bytes(b)).decode()
rnd = lambda v: math.floor(v + .5)
def stock(p): return p.setdefault('inv', dict(brush=0, spray=0, bucket=0, tnt=0))
def near(r, g, b):
    return min(range(len(PAL)), key=lambda i: (PAL[i][0]-r)**2 + (PAL[i][1]-g)**2 + (PAL[i][2]-b)**2) + 1

# ---------- Telegram ----------
async def api(method, body=None):
    if not BOT: return None
    try:
        async with S['http'].post(f'https://api.telegram.org/bot{BOT}/{method}', json=body or {}) as r:
            j = await r.json()
            return j.get('result') if j.get('ok') else None
    except Exception: return None
async def tg_file(file_id):
    f = await api('getFile', {'file_id': file_id})
    if not f: return None
    try:
        async with S['http'].get(f'https://api.telegram.org/file/bot{BOT}/{f["file_path"]}') as r: return await r.read()
    except Exception: return None
def web_app_user(init):
    if not BOT or not init: return None
    q = dict(parse_qsl(init, keep_blank_values=True)); h = q.pop('hash', '')
    s = '\n'.join(f'{k}={v}' for k, v in sorted(q.items()))
    key = hmac.new(b'WebAppData', BOT.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(key, s.encode(), hashlib.sha256).hexdigest(), h): return None
    if time.time() - int(q.get('auth_date', 0)) > 86400: return None
    try: return json.loads(q['user'])
    except Exception: return None

# ---------- состояние ----------
def load():
    try: j = json.load(open(FILE, encoding='utf-8'))
    except Exception: return
    cells[:] = base64.b64decode(j['cells'])
    for p in j['players']: players[p['id']] = p
    for c in j['clans']:
        if not c.get('tg'): continue
        c['members'] = set(c['members']); c['av'] = base64.b64decode(c['av']) if c.get('av') else None
        c['tpl'] = bytearray(base64.b64decode(c['tpl'])) if c.get('tpl') else None
        clans[c['id']] = c; S['next_clan'] = max(S['next_clan'], c['id'] + 1)
        if c['tpl']: mark(c)
def save():
    try:
        os.makedirs(DATA, exist_ok=True)
        cl = [{**c, 'members': list(c['members']), 'av': b64(c['av']) if c.get('av') else None, 'tpl': b64(c['tpl']) if c.get('tpl') else None} for c in clans.values()]
        json.dump({'cells': b64(cells), 'players': list(players.values()), 'clans': cl}, open(FILE + '.tmp', 'w', encoding='utf-8'))
        os.replace(FILE + '.tmp', FILE)
    except Exception as e: print('save', e)

# ---------- шаблоны ----------
def layout(src, lv):
    n = START * 2 ** lv; a = src['w'] / src['h']
    cols = min(G, max(1, rnd(math.sqrt(n * a)))); rows = min(G, max(1, n // cols))
    rgb = base64.b64decode(src['rgb']); tpl = bytearray(cols * rows); W, H = src['w'], src['h']
    for j in range(rows):
        for i in range(cols):
            x0 = i * W // cols; x1 = max(x0 + 1, (i + 1) * W // cols); y0 = j * H // rows; y1 = max(y0 + 1, (j + 1) * H // rows)
            r = g = b = k = 0
            for y in range(y0, y1):
                for x in range(x0, x1):
                    o = (y * W + x) * 3; r += rgb[o]; g += rgb[o+1]; b += rgb[o+2]; k += 1
            tpl[j * cols + i] = near(r / k, g / k, b / k)
    return cols, rows, tpl
def fits(c, x, y, cols, rows):
    if x < 0 or y < 0 or x + cols > G or y + rows > G: return False
    return all(owner_at[(y + j) * G + x + i] in (0, c['id']) for j in range(rows) for i in range(cols))
def clear_own(c):
    for i in range(len(owner_at)):
        if owner_at[i] == c['id']: owner_at[i] = 0
def mark(c):
    c['done'] = 0
    for j in range(c['rows']):
        for i in range(c['cols']):
            k = (c['y'] + j) * G + c['x'] + i; owner_at[k] = c['id']
            if cells[k] == c['tpl'][j * c['cols'] + i]: c['done'] += 1
def reshape(c, lv):
    cols, rows, tpl = layout(c['src'], lv)
    if not fits(c, c['x'], c['y'], cols, rows): return False
    clear_own(c); c.update(level=lv, cols=cols, rows=rows, tpl=tpl); mark(c); return True
def evaluate(c):
    if not c.get('tpl'): return
    if c['done'] == c['cols'] * c['rows']:
        if c['level'] < MAXLV and reshape(c, c['level'] + 1):
            c['broken'] = now(); notify_clan(c, f'Рисунок закрашен! Площадь выросла, закрась её за {GRACE/36e5:g} ч.'); push(c, True); return
        c['broken'] = 0
    elif c['level'] > 0 and not c.get('broken'): c['broken'] = now()
    push(c, False)

# ---------- рассылка ----------
async def _s(ws, s):
    try: await ws.send_str(s)
    except Exception: pass
js = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':'))
def send(ws, o): asyncio.ensure_future(_s(ws, js(o)))
def bcast(o):
    for ws in list(conns): send(ws, o)
def send_p(p, o):
    for ws, q in list(conns.items()):
        if q is p: send(ws, o)
def pub(c, full):
    d = dict(id=c['id'], name=c['name'], oid=c['owner'], owner=(players.get(c['owner']) or {}).get('nick', ''), members=len(c['members']), min=MIN,
             avV=c['avV'], level=c['level'], x=c['x'], y=c['y'], cols=c['cols'], rows=c['rows'], done=c['done'], total=c['cols'] * c['rows'],
             score=c['done'] if c.get('tpl') else 0, left=max(0, c['broken'] + GRACE - now()) if c.get('broken') else 0)
    if full and c.get('tpl'): d['tpl'] = b64(c['tpl'])
    return d
def push(c, full): S['rank_dirty'] = True; bcast(dict(t='clan', c=pub(c, full)))
def me_of(p):
    return dict(stars=STARS, points=p.get('points', 0), inv=stock(p), price=PRICE, id=p['id'], tg=bool(p.get('tg')), user=p.get('user', ''), avV=p.get('avV', 0),
                nick=p.get('nick', ''), clan=p['clan'], pixels=p['pixels'], donated=p['donated'], cd=max(0, p['cd'] - now()), cdT=p.get('cdT', 1000))
def notify_clan(c, msg):
    for i in c['members']:
        if i in players: send_p(players[i], dict(t='toast', msg=msg))
def rank_msg():
    top = sorted((p for p in players.values() if p.get('tg')), key=lambda p: -p['pixels'])[:30]
    return dict(t='rank', players=[dict(id=p['id'], avV=p.get('avV'), nick=p['nick'], px=p['pixels'], clan=p['clan']) for p in top], clans=[pub(c, False) for c in clans.values()])
def init_msg(p):
    return dict(t='init', secret=p['secret'], me=me_of(p), cfg=dict(min=MIN, start=START, grace=GRACE / 36e5, wall=WALL), cells=b64(cells),
                clans=[pub(c, True) for c in clans.values()], players=rank_msg()['players'])
def new_player(**kw): return dict(id=rid(), secret=rid(), nick='', clan=0, pixels=0, donated=False, cd=0, cdT=1000, **kw)

async def bind(p, u):
    t = next((q for q in players.values() if q.get('tg') == u['id']), None) or (new_player() if p.get('tg') else p)
    t.update(tg=u['id'], user=u.get('username') or '', nick=' '.join(x for x in (u.get('first_name'), u.get('last_name')) if x)[:32])
    players[t['id']] = t
    ph = await api('getUserProfilePhotos', {'user_id': u['id'], 'limit': 1})
    b = ph and ph['total_count'] and await tg_file(ph['photos'][0][0]['file_id'])
    t['av'] = b64(b) if b else ''; t['avV'] = now() if b else 0; S['rank_dirty'] = True
    if t is not p: p['moved'] = t['id']
    return t

# ---------- модерация: /admin ----------
def admin_act(m):
    c = clans.get(m.get('clan')); q = c.get('pending') if c else None
    if q and q['id'] != m.get('id'): q = None
    msg = ''
    if m.get('act') == 'remove' and c:
        clear_own(c); c.update(tpl=None, src=None, cols=0, rows=0, done=0, broken=0); push(c, False); bcast(dict(t='untpl', id=c['id'])); msg = 'Убрано'
    elif m.get('act') == 'reject' and q:
        c['pending'] = None; notify_clan(c, 'Рисунок не прошёл модерацию'); msg = 'Отклонено'
    elif m.get('act') == 'place' and q:
        cols, rows, tpl = layout(q['src'], 0)
        if not (isint(m.get('x')) and isint(m.get('y'))) or not fits(c, m['x'], m['y'], cols, rows): msg = 'Тут занято, выбери другое место'
        else:
            c['pending'] = None; clear_own(c); c.update(src=q['src'], level=0, x=m['x'], y=m['y'], cols=cols, rows=rows, tpl=tpl, broken=0)
            mark(c); push(c, True); notify_clan(c, 'Рисунок размещён на карте'); msg = 'Размещено'
    items = []
    for k in clans.values():
        if k.get('pending'):
            p = k['pending']; cols, rows, tpl = layout(p['src'], 0)
            items.append(dict(clan=k['id'], id=p['id'], name=k['name'], by=p['by'], **p['src'], cols=cols, rows=rows, tpl=b64(tpl)))
    return dict(msg=msg, pal=PAL, cells=b64(cells), items=items, live=[dict(clan=k['id'], name=k['name']) for k in clans.values() if k.get('tpl')])

# ---------- кланы ----------
def leave(p):
    c = clans.get(p['clan']); p['clan'] = 0
    if not c: return
    c['members'].discard(p['id'])
    if not c['members']:
        clear_own(c); del clans[c['id']]; bcast(dict(t='gone', id=c['id'])); S['rank_dirty'] = True
    else:
        if c['owner'] == p['id']: c['owner'] = ''
        push(c, False)
async def tg_avatar(c):
    ch = await api('getChat', {'chat_id': c['tg']}); b = ch and ch.get('photo') and await tg_file(ch['photo']['small_file_id'])
    if b: c['av'] = b; c['avV'] += 1; push(c, False)
async def join(p, raw):
    h = re.sub(r'^@', '', re.sub(r'^(https?://)?t\.me/', '', str(raw or '').strip()))
    if not p.get('tg'): return 'Сначала войди через Telegram'
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{4,31}', h): return 'Канал: @username'
    ch = await api('getChat', {'chat_id': '@' + h})
    if not ch or ch.get('type') != 'channel': return 'Канал не найден в Telegram'
    m = await api('getChatMember', {'chat_id': ch['id'], 'user_id': p['tg']})
    if not m: return f'Добавь бота @{S["bot_name"]} в администраторы канала'
    adm = m['status'] in ('creator', 'administrator')
    if not adm and m['status'] != 'member': return 'Сначала подпишись на канал'
    c = next((k for k in clans.values() if k['tg'] == ch['id']), None)
    if not c and not adm: return 'Клан может создать только админ канала'
    if not c or p['id'] not in c['members']: leave(p)
    if not c:
        c = dict(id=S['next_clan'], tg=ch['id'], name='@' + h, owner=p['id'], members=set(), av=None, avV=0, src=None, level=0, x=0, y=0, cols=0, rows=0, tpl=None, done=0, broken=0)
        S['next_clan'] += 1; clans[c['id']] = c; asyncio.ensure_future(tg_avatar(c))
    if adm and not c['owner']: c['owner'] = p['id']
    c['members'].add(p['id']); p['clan'] = c['id']; push(c, True); return None

# ---------- оружие ----------
def fill_list(x, y, c):
    t = cells[y * G + x]
    if t == c: return False
    q = deque([(x, y)]); seen = {y * G + x}; out = []
    while q and len(out) < 70:
        a, b = q.popleft(); out.append([a, b, c, len(out) * 14])
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            u, v = a + dx, b + dy; k = v * G + u
            if 0 <= u < G and 0 <= v < G and k not in seen and cells[k] == t: seen.add(k); q.append((u, v))
    return out
def ops(w, x, y, c):
    o = []
    if w == 'pencil': o.append([x, y, c, 0])
    elif w == 'brush': o = [[x + dx, y + dy, c, (abs(dx) + abs(dy)) * 40] for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    elif w == 'spray':
        for _ in range(12):
            a, r = random.random() * 6.283, random.random() * 3.4
            o.append([x + rnd(math.cos(a) * r), y + rnd(math.sin(a) * r), c, int(random.random() * 260)])
    elif w == 'bucket': return fill_list(x, y, c)
    else:
        for dy in range(-7, 8):
            for dx in range(-7, 8):
                d = math.hypot(dx, dy)
                if d <= 4.4 or (d <= 7 and random.random() < .14): o.append([x + dx, y + dy, c, 700 + rnd(d * 45)])
    return [q for q in o if 0 <= q[0] < G and 0 <= q[1] < G]
def paint(p, m):
    w, x, y, c = m.get('w'), m.get('x'), m.get('y'), m.get('c')
    if w not in CD or not (isint(x) and isint(y) and isint(c)) or not (0 <= x < G and 0 <= y < G and 1 <= c <= len(PAL)): return 'Неверный ход'
    if not p.get('tg'): return 'Сначала войди через Telegram'
    if WALL and not p['clan'] and not p['donated']: return 'Соло-игра по донату (скоро). Вступи в клан'
    if now() < p['cd']: return 'Перезарядка'
    if w != 'pencil' and stock(p).get(w, 0) <= 0: return 'Предмет закончился, купи в магазине'
    lst = ops(w, x, y, c)
    if lst is False: return 'Там уже этот цвет'
    touched = {}; n = 0
    for q in lst:
        i = q[1] * G + q[0]; old = cells[i]
        if old == q[2]: continue
        cells[i] = q[2]; n += 1; cid = owner_at[i]
        if cid:
            k = clans[cid]; t = k['tpl'][(q[1] - k['y']) * k['cols'] + q[0] - k['x']]
            k['done'] += (t == q[2]) - (t == old); touched[cid] = k
    if w != 'pencil': stock(p)[w] -= 1
    p['points'] = p.get('points', 0) + n; p['pixels'] += n; p['cd'] = now() + CD[w] * 1000; p['cdT'] = CD[w] * 1000; S['rank_dirty'] = True
    bcast(dict(t='cells', w=w, x=x, y=y, c=c, l=lst))
    for k in touched.values(): evaluate(k)
    send_p(p, dict(t='me', me=me_of(p))); return None
def buy(p, w):
    if not p.get('tg'): return 'Сначала войди через Telegram'
    if w not in PRICE: return 'Нет такого товара'
    if p.get('points', 0) < PRICE[w]: return 'Не хватает очков'
    p['points'] -= PRICE[w]; stock(p)[w] += 1; return None

# ---------- сообщения клиента ----------
async def on_msg(ws, m):
    p = conns.get(ws); err = None; t = m.get('t')
    if t == 'hello':
        p = players.get(m.get('id'))
        if not p or p['secret'] != m.get('secret'): p = new_player(); players[p['id']] = p
        if p['clan'] not in clans: p['clan'] = 0
        if p.get('moved') in players: p = players[p['moved']]
        u = web_app_user(m.get('init'))
        if u: p = await bind(p, u)
        conns[ws] = p; return send(ws, init_msg(p))
    if not p: return
    if t == 'paint': err = paint(p, m)
    elif t == 'login':
        if not S['bot_name']: err = 'Бот не настроен: нужен BOT_TOKEN'
        else:
            code = secrets.token_hex(12); codes[code] = p['id']
            asyncio.get_event_loop().call_later(600, codes.pop, code, None)
            send(ws, dict(t='login', url=f'https://t.me/{S["bot_name"]}?start={code}'))
    elif t == 'buy': err = buy(p, m.get('w'))
    elif t == 'stars':
        w = m.get('w')
        if not p.get('tg'): err = 'Сначала войди через Telegram'
        elif w not in STARS: err = 'Нет такого товара'
        else:
            url = await api('createInvoiceLink', dict(title=NAMES[w], description='Предмет для Pixel Battle: ' + NAMES[w], payload=f'{p["id"]}:{w}', provider_token='', currency='XTR', prices=[dict(label=NAMES[w], amount=STARS[w])]))
            if url: send(ws, dict(t='invoice', url=url))
            else: err = 'Не удалось создать счёт'
    elif t == 'join': err = await join(p, m.get('name'))
    elif t == 'leave': leave(p)
    elif t == 'tpl':
        c = clans.get(p['clan']); c = c if c and c['owner'] == p['id'] else None
        w, h, rgb = m.get('w'), m.get('h'), m.get('rgb')
        ok = isint(w) and isint(h) and 1 <= w <= 128 and 1 <= h <= 128 and isinstance(rgb, str)
        if ok:
            try: ok = len(base64.b64decode(rgb)) == w * h * 3
            except Exception: ok = False
        if not c: err = 'Рисунок загружает только владелец клана'
        elif len(c['members']) < MIN: err = f'Нужно {MIN} участников, сейчас {len(c["members"])}'
        elif not ok: err = 'Неверная картинка'
        elif not ADMIN: err = 'Модерация не настроена: нужен ADMIN_TOKEN'
        elif c.get('pending'): err = 'Прошлый рисунок ещё на проверке'
        else:
            c['pending'] = dict(id=rid(), src=dict(w=w, h=h, rgb=rgb), by='@' + p['user'] if p.get('user') else p['nick'])
            send(ws, dict(t='toast', msg='Рисунок отправлен на модерацию'))
    send_p(p, dict(t='me', me=me_of(p)))
    if err: send(ws, dict(t='err', msg=err))

async def poll():
    if not BOT: return
    offset = 0
    while True:
        try:
            async with S['http'].post(f'https://api.telegram.org/bot{BOT}/getUpdates', json=dict(offset=offset, timeout=25, allowed_updates=['message', 'callback_query', 'pre_checkout_query']), timeout=40) as r:
                j = await r.json()
            if not j.get('ok'): await asyncio.sleep(3); continue
            for u in j['result']:
                offset = u['update_id'] + 1
                try: await on_update(u)
                except Exception as e: print('tg', e)
        except Exception: await asyncio.sleep(3)
async def on_update(u):
    m, cb = u.get('message'), u.get('callback_query'); pc = u.get('pre_checkout_query')
    if pc:
        i, _, w = str(pc['invoice_payload']).partition(':')
        return await api('answerPreCheckoutQuery', dict(pre_checkout_query_id=pc['id'], ok=i in players and w in STARS, error_message='Товар недоступен'))
    if m and m.get('successful_payment'):
        pay = m['successful_payment']; i, _, w = str(pay['invoice_payload']).partition(':'); p = players.get(i)
        if p and w in STARS:
            seen = p.setdefault('paid', [])
            if pay['telegram_payment_charge_id'] not in seen:
                seen.append(pay['telegram_payment_charge_id']); del seen[:-50]; stock(p)[w] += 1
            send_p(p, dict(t='me', me=me_of(p))); send_p(p, dict(t='toast', msg='Куплено: ' + NAMES[w]))
        return
    if m and m['chat']['type'] == 'private' and str(m.get('text', '')).startswith('/start'):
        code = m['text'].split(' ')[1] if ' ' in m['text'] else ''
        await api('sendMessage', dict(chat_id=m['chat']['id'], text='Войти в Pixel Battle? Нажимай, только если ты сам открыл эту ссылку из игры.', reply_markup=dict(inline_keyboard=[[dict(text='Войти', callback_data='in:' + code)]]))
                  if code in codes else dict(chat_id=m['chat']['id'], text='Открой игру и нажми «Войти через Telegram».'))
    if not cb: return
    act, _, a = str(cb['data']).partition(':'); text = 'Нет доступа'
    if act == 'in':
        p = players.get(codes.get(a)); text = 'Ссылка устарела'
        if p:
            codes.pop(a, None); t = await bind(p, cb['from']); text = 'Готово, вернись в игру'
            for ws, q in list(conns.items()):
                if q is p: conns[ws] = t; send(ws, init_msg(t))
    await api('answerCallbackQuery', dict(callback_query_id=cb['id'], text=text))

# ---------- HTTP ----------
async def page(name): return web.FileResponse(os.path.join(HERE, 'public', name))
async def index(r): return await page('index.html')
async def admin_page(r): return await page('admin.html')
async def av(r):
    c = clans.get(int(r.match_info['i']) if r.match_info['i'].isdigit() else 0)
    if not c or not c.get('av'): raise web.HTTPNotFound()
    return web.Response(body=c['av'], content_type='image/jpeg', headers={'Cache-Control': 'public,max-age=3600'})
async def pav(r):
    p = players.get(r.match_info['i'])
    if not p or not p.get('av'): raise web.HTTPNotFound()
    return web.Response(body=base64.b64decode(p['av']), content_type='image/jpeg')
async def admin_api(r):
    try: m = json.loads(await r.text())
    except Exception: m = None
    if not isinstance(m, dict) or not ADMIN or not hmac.compare_digest(str(m.get('token', '')), ADMIN): raise web.HTTPForbidden()
    return web.json_response(admin_act(m))
async def grant(r):
    p = players.get(r.query.get('id', ''))
    if not ADMIN or not hmac.compare_digest(r.query.get('token', ''), ADMIN) or not p: raise web.HTTPForbidden(text='no')
    p['donated'] = True; send_p(p, dict(t='me', me=me_of(p))); return web.Response(text='ok')
async def ws_handler(r):
    ws = web.WebSocketResponse(max_msg_size=200 * 1024); await ws.prepare(r)
    async for msg in ws:
        try: m = json.loads(msg.data)
        except Exception: continue
        if isinstance(m, dict):
            try: await on_msg(ws, m)
            except Exception as e: print('msg', e)
    conns.pop(ws, None); return ws

async def loops():
    n = 0
    while True:
        await asyncio.sleep(1); n += 1
        if n % 3 == 0 and S['rank_dirty']: S['rank_dirty'] = False; bcast(rank_msg())
        if n % 10 == 0: save()
        if n % 60 == 0:
            for c in list(clans.values()):
                if c.get('broken') and now() - c['broken'] > GRACE:
                    reshape(c, 0); c['broken'] = 0; notify_clan(c, f'Рисунок не удержали: площадь сброшена до {START} клеток'); push(c, True)
async def startup(app):
    S['http'] = ClientSession(); load()
    me = await api('getMe'); S['bot_name'] = me['username'] if me else ''
    app['tasks'] = [asyncio.ensure_future(poll()), asyncio.ensure_future(loops())]
async def cleanup(app):
    save()
    for t in app['tasks']: t.cancel()
    await S['http'].close()

app = web.Application()
app.add_routes([web.get('/ws', ws_handler), web.get('/av/{i}', av), web.get('/pav/{i}', pav), web.get('/admin', admin_page),
                web.post('/admin/api', admin_api), web.get('/admin/grant', grant), web.get('/{tail:.*}', index)])
app.on_startup.append(startup); app.on_cleanup.append(cleanup)
if __name__ == '__main__': web.run_app(app, host='0.0.0.0', port=PORT)
