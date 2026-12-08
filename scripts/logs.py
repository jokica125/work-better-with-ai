#!/usr/bin/env python3
"""Reading the logs and pricing them. Used by audit.py.

Nothing here is tied to a model list or a price list that has to be kept current:
- model names are taken from the logs as they are;
- Claude prices are learned from the cost Claude Code itself writes into its logs;
- other prices come from references/prices.json or <out>/prices.json; a model with no price is left
  unpriced and reported in tokens;
- context-window sizes are taken from the Codex logs.
"""
import os, sys, json, re, hashlib, collections, shutil, time, datetime as dt

ROOT = os.path.expanduser('~/.claude/projects')
CODEX = os.path.expanduser('~/.codex')
KEEP = ('{"type":"custom-title"', '{"type":"ai-title"', '{"type":"user"', '{"type":"assistant"', '{"type":"system"', '{"type":"cost-state"')
STRIP = re.compile(r'<(system-reminder|artifact-view-context|ide_[a-z_]+|local-command-[a-z]+)\b.*?</\1>', re.S)
SYN = ('<', '[Request interrupted', 'Caveat:', 'This session is being continued', 'Base directory for this skill')
LIMIT_RX = re.compile(r"hit your|out of usage credits|spend limit|usage limit|limit reached", re.I)


def ts(s):
    try: return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone()
    except Exception: return None


def limit_kind(t):
    t = t.lower()
    if 'spend limit' in t: return 'Monthly spend limit'
    if 'out of usage credits' in t: return 'Out of usage credits'
    if 'weekly' in t: return 'Weekly limit'
    if '5-hour' in t or 'session limit' in t: return 'Session limit'
    if re.search(r'hit your \w+ limit', t): return 'Limit for one model'
    return 'Usage limit'


# ---------- prices ----------
def norm_model(m): return re.sub(r'\[.*?\]', '', m or '').strip() or 'unknown'

def model_name(m):
    """Short name for charts. Claude ids become their family name; other ids are shown as they are."""
    m = norm_model(m); x = re.match(r'claude-([a-z]+)', m)
    return x.group(1).capitalize() if x else m

def vendor(m):
    m = norm_model(m)
    return 'anthropic' if m.startswith('claude') else 'openai' if re.match(r'gpt|o\d|codex', m) else 'other'

def _rates(e): return (e['in'], e['out'], e.get('cache_read', e['in']), e.get('cache_write', e['in']), e.get('cache_write_1h', e.get('cache_write', e['in'])))

def fit_prices(rows):
    """rows: (input, output, cache read, cache write 5 min, cache write 1 h, dollars, web searches) from Claude Code's own
    cost records. Least squares for dollars per million tokens (and per search, which is fitted and then ignored).
    Returns None when the rows cannot pin the prices down or the answer does not look like a price list."""
    rows = [r for r in rows if r[5] > 0]
    cols = [j for j in (0, 1, 2, 3, 4, 6) if any(r[j] for r in rows)]
    n = len(cols)
    if not n or len(rows) < n + 3: return None
    X = [[r[j] / (1 if j == 6 else 1e6) for j in cols] for r in rows]; y = [r[5] for r in rows]
    A = [[sum(x[a] * x[b] for x in X) for b in range(n)] + [sum(x[a] * v for x, v in zip(X, y))] for a in range(n)]
    for i in range(n):                                    # Gaussian elimination with pivoting
        p = max(range(i, n), key=lambda k: abs(A[k][i]))
        if abs(A[p][i]) < 1e-12: return None
        A[i], A[p] = A[p], A[i]
        for k in range(n):
            if k != i:
                f = A[k][i] / A[i][i]
                A[k] = [u - f * v for u, v in zip(A[k], A[i])]
    w = dict(zip(cols, (A[i][n] / A[i][i] for i in range(n))))
    err = sum(abs(sum(a * w[c] for a, c in zip(x, cols)) - v) for x, v in zip(X, y)) / sum(y)
    i, o, cr = w.get(0), w.get(1), w.get(2)
    if err > 0.03 or not i or not o or i <= 0 or not i <= o <= 12 * i or (cr is not None and not 0 < cr <= i): return None
    for k in (3, 4):
        if k in w and not 0.5 * i <= w[k] <= 3 * i: return None
    return [round(w[k], 4) if k in w else None for k in range(5)]


class Pricer:
    def __init__(self, files, cost_rows):
        self.entries = []; self.as_of = None; self.cache = {}; self.how = {}; self.learned = {}
        for f in files:                                   # later files are lower priority
            try: d = json.load(open(f, encoding='utf-8'))
            except Exception: continue
            self.as_of = self.as_of or d.get('as_of')
            for e in d.get('models') or []:
                try: re.compile(e['match']); _rates(e); self.entries.append(e)
                except Exception: pass
        by = collections.defaultdict(list)
        for r in cost_rows: by[norm_model(r[0])].append(r[1:])
        for m, rows in by.items():
            if len(rows) < 5: continue                    # too little to learn from: the table, if it has the model
            e = self._table(m); fit = fit_prices(rows); real = sum(x[5] for x in rows)
            if fit:                                       # a kind of token never seen in the rows keeps the table price, or one derived from input
                base = _rates(e) if e else (None,) * 5; i = fit[0]
                r = [fit[k] if fit[k] is not None else base[k] for k in range(5)]
                self.learned[m] = dict(rates=(i, r[1], r[2] if r[2] is not None else 0.1 * i, r[3] if r[3] is not None else 1.25 * i, r[4] if r[4] is not None else 2 * i)); self.how[m] = 'learned'
                continue
            # no clean fit (fast mode, tiered prices, search fees): take the shape of the price list from the table, or a usual
            # shape if the model is not in it, and scale it so the total matches what Claude Code recorded
            if e: est = sum(self._cost(e, *x[:5]) for x in rows)
            else: est = sum((x[0] + 5 * x[1] + 0.1 * x[2] + 1.25 * x[3] + 2 * x[4]) / 1e6 for x in rows)
            if est <= 0 or real <= 0: continue
            k = real / est
            if e:
                if 0.97 < k < 1.03: self.how[m] = 'checked'
                elif 0.5 <= k <= 3: self.learned[m] = dict(rates=None, scale=k); self.how[m] = 'scaled'
            else: self.learned[m] = dict(rates=(k, 5 * k, 0.1 * k, 1.25 * k, 2 * k)); self.how[m] = 'blended'

    def _table(self, m):
        for e in self.entries:
            if re.search(e['match'], m): return e
        return None

    @staticmethod
    def _cost(e, i, o, cr, c5, c1):
        r = _rates(e['above']) if e.get('above') and i + cr + c5 + c1 > e.get('above_tokens', 1e18) else _rates(e)
        return (i * r[0] + o * r[1] + cr * r[2] + c5 * r[3] + c1 * r[4]) / 1e6

    def cost(self, model, i, o, cr, c5, c1):
        """Dollars for one call, or None when the model has no known price."""
        m = norm_model(model)
        L = self.learned.get(m)
        if L and L.get('rates'):
            r = L['rates']; return (i * r[0] + o * r[1] + cr * r[2] + c5 * r[3] + c1 * r[4]) / 1e6
        if m not in self.cache: self.cache[m] = self._table(m)
        e = self.cache[m]
        if not e: return None
        self.how.setdefault(m, 'table')
        return self._cost(e, i, o, cr, c5, c1) * (L['scale'] if L else 1)

    def input_price(self, model):
        m = norm_model(model); L = self.learned.get(m)
        if L and L.get('rates'): return L['rates'][0]
        e = self._table(m)
        return e['in'] * (L['scale'] if L else 1) if e else None

    def smaller(self, model, seen):
        """A cheaper model of the same maker, for the 'what if helpers ran one size down' scenario:
        the dearest model the person has actually used that costs at most 60% of this one."""
        p = self.input_price(model)
        if p is None: return None
        c = [(self.input_price(s), s) for s in seen if vendor(s) == vendor(model)]
        c = [(q, s) for q, s in c if q is not None and q <= 0.6 * p]
        return max(c)[1] if c else None

    def stale_days(self):
        try: return (dt.date.today() - dt.date.fromisoformat(self.as_of)).days
        except Exception: return None


# ---------- Claude Code logs ----------
def scan_file(path, side, S):
    try: fh = open(path, encoding='utf-8', errors='replace')
    except Exception: S['unreadable'] += 1; return
    for l in fh:
        if l.startswith('{"type":"') and not l.startswith(KEEP): continue
        try: o = json.loads(l)
        except Exception: continue
        t = o.get('type')
        if t in ('custom-title', 'ai-title'):
            if not side: S['title'] = o.get('customTitle') or o.get('aiTitle') or S['title']
        elif t == 'cost-state':
            if not side and isinstance(o.get('modelUsage'), dict): S['cost_state'][o.get('startTime')] = o['modelUsage']
        elif t == 'system':
            if o.get('subtype') == 'compact_boundary': S['compactions'] += 1
        elif t == 'assistant':
            m = o.get('message') or {}
            if m.get('model') == '<synthetic>' or o.get('isApiErrorMessage'):
                tx = ' '.join(b.get('text', '') for b in m.get('content') or [] if isinstance(b, dict))[:200]
                if not side and LIMIT_RX.search(tx) and 'not your usage limit' not in tx: S['limits'].append((o.get('timestamp'), limit_kind(tx), None))
                continue
            u = m.get('usage') or {}; cc = u.get('cache_creation') or {}
            for b in m.get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use': S['tool_ids'].add(b.get('id'))
            c5 = cc.get('ephemeral_5m_input_tokens') or 0; c1 = cc.get('ephemeral_1h_input_tokens') or 0
            if not cc: c5 = u.get('cache_creation_input_tokens') or 0
            mid = m.get('id') or o.get('uuid')
            S['calls'][mid] = (mid, o.get('timestamp'), m.get('model'), 'helper' if side else False, u.get('input_tokens') or 0,
                               u.get('output_tokens') or 0, u.get('cache_read_input_tokens') or 0, c5, c1, None, None)
        elif t == 'user':
            c = (o.get('message') or {}).get('content'); text = None; is_tr = False
            if isinstance(c, str): text = c
            elif isinstance(c, list):
                parts = []
                for b in c:
                    if not isinstance(b, dict): continue
                    if b.get('type') == 'tool_result':
                        is_tr = True; S['tool_results'] += 1
                        if b.get('is_error'): S['tool_errors'] += 1
                    elif b.get('type') == 'text': parts.append(b.get('text') or '')
                text = '\n'.join(parts)
            if is_tr or side: continue
            org = o.get('origin'); kind = org.get('kind') if isinstance(org, dict) else None
            tx = STRIP.sub('', text or '').lstrip()
            if tx.startswith('[Request interrupted'): S['interrupts'] += 1; S['stops'].append(o.get('timestamp')); continue
            if kind == 'human' or (kind is None and tx and not tx.startswith(SYN) and o.get('turnOrigin') in (None, 'human')):
                S['prompts'].append((o.get('timestamp'), hashlib.md5(tx[:300].encode()).hexdigest()[:10], len(tx)))
            elif tx.startswith('<scheduled-task') and not S['prompts']: S['sched'] = True


def scan_session(main):
    S = dict(calls={}, tool_ids=set(), title=None, compactions=0, tool_results=0, tool_errors=0, interrupts=0,
             prompts=[], sched=False, limits=[], cost_state={}, unreadable=0, stops=[])
    scan_file(main, False, S)
    d = main[:-6]
    if os.path.isdir(d):
        for dp, _, fn in os.walk(d):
            for f in fn:
                if f.endswith('.jsonl'): scan_file(os.path.join(dp, f), True, S)
    if not S['calls']: return dict(empty=True, unreadable=S['unreadable'])
    rows = []
    for mu in S['cost_state'].values():                   # one row per run of the session: tokens by kind and what Claude Code says they cost
        for m, u in mu.items():
            if not isinstance(u, dict) or not u.get('costUSD'): continue
            c5 = u.get('cacheCreationEphemeral5mInputTokens') or 0; c1 = u.get('cacheCreationEphemeral1hInputTokens') or 0
            if not c5 and not c1: c5 = u.get('cacheCreationInputTokens') or 0
            rows.append((m, u.get('inputTokens') or 0, u.get('outputTokens') or 0, u.get('cacheReadInputTokens') or 0, c5, c1, u['costUSD'], u.get('webSearchRequests') or 0))
    return dict(src='claude', id=os.path.basename(main)[:-6], path=main, title=S['title'], calls=list(S['calls'].values()),
                prompts=S['prompts'], tools=len(S['tool_ids']), tool_results=S['tool_results'], limits=S['limits'],
                tool_errors=S['tool_errors'], interrupts=S['interrupts'], compactions=S['compactions'], sched=S['sched'],
                kind='human', parent=None, cost_rows=rows, unreadable=S['unreadable'], stops=S['stops'])


# ---------- Codex logs (~/.codex/sessions and archived_sessions, rollout-*.jsonl, older ones .jsonl.zst) ----------
CX_TYPE = re.compile(r'"type":"([a-z_]+)"')
CX_ID = re.compile(r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl(?:\.zst)?$')
CX_TOOL = re.compile(r'"type":"(CommandExecution|McpToolCall|FileChange)"')
CX_ITEM_ID = re.compile(r'"id":"([^"]{6,80})"')
CX_SKIP = ('[external unsupported block', '# AGENTS.md instructions', '[Request interrupted')

def codex_text(p):
    return '\n'.join(x.get('text', '') for x in p.get('content') or [] if isinstance(x, dict) and x.get('text'))

CX_CONTEXT = re.compile(r'\s*<(recommended_plugins|environment_context|in-app-browser-context|image)\b[^>]*>(?:.*?</\1>)?\s*', re.S)

def _cx_clean(tx):
    tx = (tx or '').strip()
    if tx.startswith('<send_user_message_question_reply>'):      # the person's answer to a question Codex asked
        return re.sub(r'</?send_user_message_question_reply>', '', tx).strip()
    while True:                                                  # context Codex puts in front of what the person typed
        m = CX_CONTEXT.match(tx)
        if not m or not m.end(): break
        tx = tx[m.end():]
    tx = tx.replace('</image>', '').strip()
    if not tx or tx.startswith('<') or tx.startswith(CX_SKIP): return ''
    return tx

def codex_user_text(p):
    """What the person typed in this message, or '' when all of it is text Codex put into the conversation itself.
    Each part of the message is judged on its own. Used for counting and for transcripts alike."""
    if isinstance(p, str): return _cx_clean(p)
    return '\n'.join(x for x in (_cx_clean(c.get('text')) for c in p.get('content') or [] if isinstance(c, dict) and c.get('text')) if x)

def zstd_ok():
    try:
        from compression import zstd; return True       # Python 3.14+
    except Exception: return bool(shutil.which('zstd'))

def cx_open(path):
    """Codex compresses older session files (.jsonl.zst). Read them with Python's own zstd (3.14+) or the zstd program."""
    if not path.endswith('.zst'): return open(path, encoding='utf-8', errors='replace')
    try:
        from compression import zstd
        return zstd.open(path, 'rt', encoding='utf-8', errors='replace')
    except ImportError:
        import subprocess, io
        p = subprocess.Popen(['zstd', '-dc', path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        return io.TextIOWrapper(p.stdout, encoding='utf-8', errors='replace')

def _json_at(s, i):
    """The JSON object that starts at s[i] ('{'), found by matching braces outside strings."""
    d = 0; q = False; e = False
    for j in range(i, min(len(s), i + 20000)):
        c = s[j]
        if q:
            if e: e = False
            elif c == '\\': e = True
            elif c == '"': q = False
        elif c == '"': q = True
        elif c == '{': d += 1
        elif c == '}':
            d -= 1
            if not d:
                try: return json.loads(s[i:j + 1])
                except Exception: return None
    return None

def _find_key(x, key):
    if isinstance(x, dict):
        if x.get(key): return x[key]
        for v in x.values():
            r = _find_key(v, key)
            if r: return r
    return None

def _cx_call(mid, t, model, u, effort, window):
    cr = u.get('cached_input_tokens') or 0; cw = u.get('cache_write_input_tokens') or 0
    return (mid, t, model or 'unknown', False, max(0, (u.get('input_tokens') or 0) - cr - cw), u.get('output_tokens') or 0, cr, cw, 0, effort, window)

def scan_codex(path):
    """One Codex session file into the same shape scan_session returns. Lines can be many megabytes
    (pasted images), so the record type is read from the start of the line before anything is parsed."""
    calls = {}; old = {}; seen_total = None; prompts = []; limits = []; tools = 0; aborted = 0; compactions = 0; stops = []
    model = None; effort = None; window = None; meta = None; pct = {}; items = {}
    try:
        fh = cx_open(path)
        for l in fh:
            head = l[:400]; m = CX_TYPE.search(head); t = m.group(1) if m else None
            if t == 'compacted':
                compactions += 1; k = l.find('"latest_token_usage_record":{')
                if k < 0: continue
                rec = _json_at(l, k + 28) or {}; u = rec.get('usage') or (rec.get('payload') or {}).get('usage')
                rid = rec.get('response_id') or (rec.get('payload') or {}).get('response_id')
                tm = re.search(r'"timestamp":"([^"]+)"', head)
                if u and rid and rid not in calls: calls[rid] = _cx_call(rid, rec.get('timestamp') or (tm.group(1) if tm else None), model, u, effort, window)
                continue
            if t == 'response_item':
                if '"payload":{"type":"function_call"' in head or '"payload":{"type":"custom_tool_call"' in head: tools += 1; continue
                if '"payload":{"type":"message"' not in head or '"role":"user"' not in head: continue
            elif t == 'event_msg':
                if '"type":"turn_aborted"' in head:
                    aborted += 1; tm = re.search(r'"timestamp":"([^"]+)"', head); stops.append(tm.group(1) if tm else None); continue
                if '"type":"item_completed"' in head:
                    k = CX_TOOL.search(l)
                    if k:
                        i = CX_ITEM_ID.search(l, k.start() - 200 if k.start() > 200 else 0)
                        items[i.group(1) if i else len(items)] = '"status":"failed"' in l
                    continue
                if '"type":"token_count"' not in head: continue
            elif t not in ('session_meta', 'turn_context', 'token_usage_record'): continue
            try: o = json.loads(l)
            except Exception: continue
            p = o.get('payload') or {}
            if t == 'session_meta':
                if meta is None: meta = p                  # the first header is this session's own; a forked file carries its parent's after it
            elif t == 'turn_context': model = p.get('model') or model; effort = p.get('effort') or p.get('reasoning_effort') or effort
            elif t == 'token_usage_record':
                mid = p.get('response_id') or f"{path}:{o.get('ordinal')}"
                calls[mid] = _cx_call(mid, o.get('timestamp'), model, p.get('usage') or {}, effort, window)
            elif t == 'event_msg':
                rl = p.get('rate_limits') or {}
                for slot in ('primary', 'secondary'):
                    w = rl.get(slot) or {}; now = w.get('used_percent') or 0; mins = w.get('window_minutes')
                    if now >= 100 > pct.get(slot, 0):
                        kind = 'Session limit' if mins and mins <= 600 else 'Weekly limit' if mins and mins <= 11000 else 'Usage limit'
                        limits.append((o.get('timestamp'), kind, f"codex:{mins}:{w.get('resets_at')}"))
                    pct[slot] = now
                info = p.get('info') or {}; window = info.get('model_context_window') or window
                tot = (info.get('total_token_usage') or {}).get('total_tokens'); u = info.get('last_token_usage') or {}
                if u and tot != seen_total:               # older Codex versions record usage only here, repeated: count each change once
                    seen_total = tot; mid = f"tc:{o.get('timestamp')}:{tot}"
                    old[mid] = _cx_call(mid, o.get('timestamp'), model, u, effort, window)
            elif t == 'response_item':
                tx = codex_user_text(p)
                if tx: prompts.append((o.get('timestamp'), hashlib.md5(tx[:300].encode()).hexdigest()[:10], len(tx)))
    except Exception:
        return dict(empty=True, unreadable=1)
    if calls and old:                                     # a session that began on an older version: keep its early usage too
        first = min((c[1] for c in calls.values() if c[1]), default='')
        calls.update({k: v for k, v in old.items() if v[1] and v[1] < first})
    calls = calls or old
    if not calls: return dict(empty=True, unreadable=0)
    meta = meta or {}; src = meta.get('source'); tsrc = meta.get('thread_source')
    kind = 'review' if tsrc == 'guardian_review' else 'helper' if (isinstance(src, dict) or tsrc == 'subagent') else 'human'
    m = CX_ID.search(path)
    return dict(src='codex', id=m.group(1) if m else os.path.basename(path).split('.jsonl')[0], path=path, title=None, calls=list(calls.values()),
                prompts=prompts, tools=tools, tool_results=len(items), limits=limits, tool_errors=sum(items.values()), interrupts=aborted,
                compactions=compactions, sched=False, kind=kind, parent=_find_key(src, 'parent_thread_id') or (meta.get('session_id') if meta.get('session_id') != meta.get('id') else None) or meta.get('forked_from_id'),
                cost_rows=[], unreadable=0, stops=stops)


def codex_db():
    """Codex keeps one row per session in its own database: who started it, the model, the title, and which session spawned which.
    Read only. If the database is missing or has changed shape, the logs alone are used."""
    T, E = {}, {}
    try:
        import sqlite3, glob
        fs = sorted(glob.glob(os.path.join(CODEX, 'state_*.sqlite')), key=lambda f: int(re.search(r'state_(\d+)', f).group(1)))
        con = sqlite3.connect(f'file:{fs[-1]}?mode=ro', uri=True, timeout=2)
        cols = {r[1] for r in con.execute('pragma table_info(threads)')}
        want = [c for c in ('id', 'thread_source', 'title', 'name') if c in cols]
        for row in con.execute(f'select {",".join(want)} from threads'):
            d = dict(zip(want, row)); T[d['id']] = d
        try:
            for p, c in con.execute('select parent_thread_id, child_thread_id from thread_spawn_edges'): E[c] = p
        except Exception: pass
        con.close()
    except Exception: pass
    return T, E


def codex_titles():
    T = {}
    try:
        for l in open(os.path.join(CODEX, 'session_index.jsonl'), encoding='utf-8', errors='replace'):
            try: o = json.loads(l); T[o['id']] = o.get('thread_name')
            except Exception: pass
    except Exception: pass
    return T


def codex_attach(raw):
    """Give each Codex helper agent's and automatic review's usage to the session of the person who started it,
    the way Claude Code's helper agents already sit inside their session."""
    T, E = codex_db(); titles = codex_titles()
    cx = {r['id']: r for r in raw if r['src'] == 'codex'}
    for r in cx.values():
        d = T.get(r['id']) or {}
        k = d.get('thread_source')
        if k == 'guardian_review': r['kind'] = 'review'
        elif k == 'subagent': r['kind'] = 'helper'
        elif k in ('user', 'voice_chat', 'chatgpt_handoff'): r['kind'] = 'human'
        r['parent'] = E.get(r['id']) or r['parent']
        r['title'] = titles.get(r['id']) or d.get('name') or d.get('title') or None
    own = {c[0] for r in cx.values() if r['kind'] == 'human' for c in r['calls']}
    gone = set()
    for r in cx.values():
        if r['kind'] == 'human': continue
        # a helper's file starts with a copy of its parent's conversation: that part is the parent's, not the helper's
        r['calls'] = [c[:3] + (r['kind'],) + c[4:] for c in r['calls'] if c[0] not in own]; r['prompts'] = []
        p = r; hops = 0
        while p and p['kind'] != 'human' and hops < 6: p = cx.get(p.get('parent')); hops += 1
        if p and p is not r and p['kind'] == 'human':
            p['calls'] += r['calls']; p['tools'] += r['tools']; p['tool_results'] += r['tool_results']; p['tool_errors'] += r['tool_errors']
            gone.add(r['id'])
        else: r['sched'] = True                           # no parent on this computer: counted, but not as one of the person's sessions
    return [r for r in raw if not (r['src'] == 'codex' and r['id'] in gone)]


def scan_any(job):
    try: return scan_codex(job[1]) if job[0] == 'codex' else scan_session(job[1])
    except Exception: return dict(empty=True, unreadable=1)


def find_jobs(source):
    jobs = []; zskip = 0
    if source in ('auto', 'claude') and os.path.isdir(ROOT):
        for proj in os.listdir(ROOT):
            pd = os.path.join(ROOT, proj)
            if os.path.isdir(pd): jobs += [('claude', os.path.join(pd, f)) for f in os.listdir(pd) if f.endswith('.jsonl')]
    zok = zstd_ok()
    if source in ('auto', 'codex'):
        for sub in ('sessions', 'archived_sessions'):
            for dp, _, fn in os.walk(os.path.join(CODEX, sub)):
                for f in fn:
                    fp = os.path.join(dp, f)
                    if f.endswith('.jsonl'):
                        try:
                            if time.time() - os.path.getmtime(fp) < 120: continue      # the session running this audit
                        except OSError: pass
                        jobs.append(('codex', fp))
                    elif f.endswith('.jsonl.zst'):
                        if zok: jobs.append(('codex', fp))
                        else: zskip += 1
    return jobs, zskip


# ---------- shortened transcripts for the reading step ----------
def _short(tx, n=1200):
    """Long assistant messages keep their start and their end (where the summary or the question usually is)."""
    return tx if len(tx) <= n else tx[:n * 2 // 3] + ' [… cut …] ' + tx[-n // 3:]

def _user(tx): return tx if len(tx) <= 2500 else tx[:2500] + ' [… cut …]'

SECRET = re.compile(r'(?i)(?<![A-Za-z])((?:api[ _-]?key|access[ _-]?key|token|secret|password|passwd|lozinka|bearer|authorization)(?![\w\-]))(["\'`]?\s*[:=]?\s*["\'`]?)([^\s"\'`<>]{8,})')
KEYLIKE = re.compile(r'\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])(?:sk|pk|rk|ghp|gho|xox[abp]|AKIA|AIza|eyJ)[A-Za-z0-9_\-\.]{16,}'
                     r'|\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[a-z])(?=[A-Za-z0-9]*[A-Z])[A-Za-z0-9]{40,}\b'
                     r'|\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{32,}\b')

def _secret(m):
    """'token: abc…' and 'lozinka `abc…`' are secrets; 'token consumption' and 'password manager' are ordinary talk."""
    word, gap, val = m.groups()
    marked = bool(re.search(r'[:=]', gap)) or gap[-1:] in '"\'`'
    mixed = bool(re.search(r'\d', val)) and bool(re.search(r'[A-Za-z]', val))
    return word + gap + '[secret removed]' if val[0].isalnum() and (marked or mixed) else m.group(0)

def mask(txt):
    """Passwords and keys people paste into a session have no business in front of a reader."""
    known = ('sk', 'pk', 'rk', 'gh', 'xo', 'AK', 'AI', 'ey')        # a known key shape is a secret; a long hash or id may be either
    return KEYLIKE.sub(lambda m: '[secret removed]' if m.group(0)[:2] in known and re.match(r'(?:sk|pk|rk|ghp|gho|xox[abp]|AKIA|AIza|eyJ)', m.group(0)) else '[long code removed]', SECRET.sub(_secret, txt))

def _cut(out):
    out = out + ['[END OF SESSION: nothing follows in the log]']
    txt = mask('\n\n'.join(out))
    if len(txt) > 400000:                                  # cut between messages, never inside one
        a = txt.rfind('\n\n', 0, 200000); b = txt.find('\n\n', len(txt) - 200000)
        txt = txt[:a if a > 0 else 200000] + '\n\n[… middle of session omitted …]\n\n' + txt[b + 2 if b > 0 else -200000:]
    return txt

def condense(path):
    out, seen, tools, idx = [], set(), [], {}
    def flush():
        if tools:
            out.append('[Assistant used tools: ' + ', '.join(tools[:14]) + (f' … +{len(tools)-14}' if len(tools) > 14 else '') + ']'); tools.clear(); idx.clear()
    for l in open(path, encoding='utf-8', errors='replace'):
        if l.startswith('{"type":"') and not l.startswith(('{"type":"user"', '{"type":"assistant"')): continue
        try: o = json.loads(l)
        except Exception: continue
        m = o.get('message') or {}; c = m.get('content')
        if o.get('type') == 'assistant' and isinstance(c, list):
            for b in c:
                if not isinstance(b, dict): continue
                if b.get('type') == 'text' and (b.get('text') or '').strip():
                    flush(); out.append('ASSISTANT: ' + _short(b['text'].strip()))
                elif b.get('type') == 'tool_use' and b.get('id') not in seen:
                    seen.add(b.get('id')); idx[b.get('id')] = len(tools); tools.append((b.get('name') or '?').split('__')[-1])
        elif o.get('type') == 'user':
            if isinstance(c, list):
                tr = [b for b in c if isinstance(b, dict) and b.get('type') == 'tool_result']
                if tr:
                    for b in tr:                           # the output is left out; that the tool failed is kept
                        i = idx.get(b.get('tool_use_id'))
                        if b.get('is_error') and i is not None and i < len(tools) and not tools[i].endswith('(failed)'): tools[i] += ' (failed)'
                    continue
                c = '\n'.join(b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text')
            if not isinstance(c, str): continue
            tx = STRIP.sub('', c).strip()
            if not tx: continue
            org = o.get('origin'); kind = org.get('kind') if isinstance(org, dict) else None
            flush()
            if tx.startswith('[Request interrupted'): out.append('[USER INTERRUPTED THE ASSISTANT]')
            elif kind == 'human' or (kind is None and not tx.startswith(SYN)):
                out.append(f"USER ({(o.get('timestamp') or '')[:16]}): " + _user(tx))
            elif tx.startswith('This session is being continued'): out.append('[CONTEXT WAS COMPACTED]')
    flush()
    return _cut(out)

def condense_codex(path):
    out, tools = [], []
    def flush():
        if tools:
            out.append('[Assistant used tools: ' + ', '.join(tools[:14]) + (f' … +{len(tools)-14}' if len(tools) > 14 else '') + ']'); tools.clear()
    for l in cx_open(path):
        head = l[:400]
        if '"type":"response_item"' not in head:
            if '"type":"compacted"' in head: flush(); out.append('[CONTEXT WAS COMPACTED]')
            elif '"type":"turn_aborted"' in head: flush(); out.append('[A TURN WAS STOPPED BEFORE IT FINISHED]')
            elif '"type":"item_completed"' in head and tools and CX_TOOL.search(l) and '"status":"failed"' in l and not tools[-1].endswith('(failed)'): tools[-1] += ' (failed)'
            continue
        if '"payload":{"type":"function_call_output"' in head or '"payload":{"type":"custom_tool_call_output"' in head or '"payload":{"type":"reasoning"' in head: continue
        try: o = json.loads(l)
        except Exception: continue
        p = o.get('payload') or {}
        if p.get('type') in ('function_call', 'custom_tool_call'): tools.append(p.get('name') or '?')
        elif p.get('type') == 'message':
            if p.get('role') == 'user':
                tx = codex_user_text(p)
                if tx: flush(); out.append(f"USER ({(o.get('timestamp') or '')[:16]}): " + _user(tx))
            elif p.get('role') == 'assistant':
                tx = codex_text(p).strip()
                if tx: flush(); out.append('ASSISTANT: ' + _short(tx))
    flush()
    return _cut(out)
