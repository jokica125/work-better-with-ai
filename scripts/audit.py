#!/usr/bin/env python3
"""Usage audit for Claude Code and Codex: reads the logs on this computer.

  audit.py --out DIR                build the report from the logs (and any verdicts already in DIR/verdicts)
  audit.py --out DIR --prepare 15   write shortened transcripts of 15 unread sessions into DIR/work (10 costliest, 5 at random)
  audit.py --out DIR --days 90      only sessions started in the last 90 days

DIR gets:
  report.html                       private: session titles, advice
  ai-usage-summary-<name>-<code>.json counts and fixed categories only: the file a team lead collects
"""
import os, sys, json, re, html, hashlib, argparse, collections, shutil, datetime as dt
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logs, viz
from logs import ts, model_name, norm_model

VERSION = 4                                # of the shared file
RUBRIC = 3                                 # of references/reader-brief.md; verdicts written to another rubric are not mixed in
CTX_LIMIT = 150_000                        # re-reading history beyond this, per call, is shown as the cost of long history
LONG_ABS, LONG_REL = 300_000, 0.7          # a "very long session": this many tokens of context, or this share of the model's window when the log gives it
COLD_GAP, COLD_MIN = 3600, 50_000

def ctx_bucket(c):
    return '<50k' if c < 5e4 else '50-150k' if c < 1.5e5 else '150-300k' if c < 3e5 else '300-600k' if c < 6e5 else '600k+'
CTXB = ['<50k', '50-150k', '150-300k', '300-600k', '600k+']


def measure(raw, P):
    """Count forked sessions once (same calls and prompts appear in several files), then compute per-session numbers."""
    for r in raw: r['t0'] = min((c[1] for c in r['calls'] if c[1]), default='9')
    raw.sort(key=lambda r: (r['t0'], -len(r['calls']), r['id']))   # ties are forks: the fuller copy keeps the shared history
    seen_models = {norm_model(c[2]) for r in raw for c in r['calls']}
    smaller = {m: P.smaller(m, seen_models) for m in seen_models}
    seen_c, seen_p, seen_l, seen_s, out, limits = set(), set(), set(), set(), [], []
    for r in raw:
        for l in r['limits']:
            k = l[2] or (l[0], l[1])
            if l[0] and k not in seen_l: seen_l.add(k); limits.append(l[:2])
        calls = []
        for c in r['calls']:
            if c[0] in seen_c: continue
            seen_c.add(c[0]); t = ts(c[1]) if c[1] else None
            if t: calls.append((t,) + c[2:])
        prompts = []
        for p in r['prompts']:
            if (p[0], p[1]) in seen_p: continue
            seen_p.add((p[0], p[1])); t = ts(p[0]) if p[0] else None
            if t: prompts.append((t, p[2]))
        if not calls: continue
        calls.sort(key=lambda c: c[0]); prompts.sort(key=lambda p: p[0])
        C = collections.Counter
        s = dict(src=r['src'], id=r['id'], path=r['path'], title=r['title'] or '(untitled)', sched=r['sched'] or not prompts,
                 start=calls[0][0], end=calls[-1][0], np=len(prompts), n_calls=len(calls), tools=r['tools'],
                 tool_results=r['tool_results'], tool_errors=r['tool_errors'], interrupts=r['interrupts'],
                 compactions=r['compactions'], cost=0.0, sub_cost=0.0, sub_down=0.0, review_cost=0.0, excess=0.0, cold=0.0, cold_n=0,
                 byctx=C(), byday=C(), fam=C(), subfam=C(), effort=C(), unpriced=C(), maxctx=0, p_ctx=C(), p_days=C(), xday=C(), active_min=0.0, s_days=C())
        for x in r.get('stops') or []:               # times the person stopped the assistant mid-answer; a fork repeats its parent's
            t = ts(x) if x else None
            if t and x not in seen_s: seen_s.add(x); s['s_days'][t.date().isoformat()] += 1
        prev_main = None; prev = None; main_ctx = []
        for t, model, side, i, o, cr, c5, c1, effort, window in calls:
            c = P.cost(model, i, o, cr, c5, c1); name = model_name(model)
            if c is None: s['unpriced'][norm_model(model)] += i + o + cr + c5 + c1; c = 0.0
            ctx = i + cr + c5 + c1; day = t.date().isoformat()
            s['cost'] += c; s['byctx'][ctx_bucket(ctx)] += c; s['byday'][day] += c; s['fam'][name] += c
            if effort: s['effort'][effort] += c
            if prev and (t - prev).total_seconds() < 300: s['active_min'] += (t - prev).total_seconds() / 60
            prev = t
            if side == 'review': s['review_cost'] += c; continue
            if side:
                s['sub_cost'] += c; s['subfam'][name] += c; q = smaller.get(norm_model(model))
                s['sub_down'] += (P.cost(q, i, o, cr, c5, c1) or c) if q else c
                continue
            s['maxctx'] = max(s['maxctx'], ctx)
            main_ctx.append((t, ctx, ctx >= LONG_ABS or bool(window and ctx >= LONG_REL * window)))
            if cr > CTX_LIMIT: x = P.cost(model, 0, 0, cr - CTX_LIMIT, 0, 0) or 0; s['excess'] += x; s['xday'][day] += x
            if prev_main and (t - prev_main).total_seconds() > COLD_GAP and c5 + c1 > COLD_MIN:
                x = P.cost(model, 0, 0, 0, c5, c1) or 0; s['cold'] += x; s['cold_n'] += 1; s['xday'][day] += x
            prev_main = t
        j = 0
        for t, n in prompts:                       # how full the context was when each prompt was typed
            while j < len(main_ctx) and main_ctx[j][0] < t: j += 1
            m = main_ctx[j] if j < len(main_ctx) else (main_ctx[-1] if main_ctx else (t, 0, False))
            s['p_ctx'][ctx_bucket(m[1])] += 1; s['p_days'][(t.date().isoformat(), m[2])] += 1
        out.append(s)
    return out, limits


# ---------- verdicts from the reading step ----------
KINDS = ['product build', 'data analysis', 'research', 'writing/content', 'design/media', 'workshop/teaching', 'email/admin', 'personal', 'other']
OUTCOMES = ['finished', 'mostly finished', 'partly', 'abandoned', 'unclear']
CHECKED = ['yes', 'no', 'not_needed', 'cannot_tell']
ACCEPTED = ['yes', 'no', 'cannot_tell']
WASTE = ['user', 'assistant', 'both', 'none']
CORR = [('misunderstood_request', 'Misunderstood the request'), ('style_or_voice', 'Style or voice'),
        ('wrong_or_unverified_fact', 'Wrong or unverified fact'), ('overbuilt_or_too_long', 'Overbuilt or too long'),
        ('wrong_approach', 'Chose a wrong approach'), ('did_not_verify_own_work', 'Did not check own work'), ('ignored_stated_preference', 'Did not follow an instruction already given'),
        ('did_instead_of_asking', 'Acted when it should have asked'), ('asked_instead_of_doing', 'Asked when it should have acted'),
        ('changed_mind', 'The person changed what they wanted'), ('other', 'Other')]
USER_SIDE = {'changed_mind'}               # corrections that are not the assistant's mistake
HABITS = [('say_done', 'Say the result you want and how you will know it is done'), ('ask_evidence', 'Ask how the result was checked before accepting it'),
          ('new_session', 'Start a new session when the topic changes'), ('give_files', 'Give the files, links or examples'),
          ('budget', 'Say how long or how big it may be'), ('other', 'Other')]
FIXES = [('ask_first', 'Ask or outline before building big'), ('verify', 'Check its own work and facts'),
         ('shorter', 'Keep it short and simple'), ('saved_rules', 'Follow saved rules and instructions already given'), ('other', 'Other')]

def _int(x):
    try: return max(0, int(x))
    except Exception: return None
def _tri(x): return x if isinstance(x, bool) else None
def _strs(x, n, cap=300):
    x = [x] if isinstance(x, str) else (x if isinstance(x, list) else [])
    return [str(i).strip()[:cap] for i in x if isinstance(i, str) and i.strip()][:n]

def clean_verdict(v):
    """A verdict in the shape this script counts, or a reason it cannot be used. Anything outside the fixed
    categories is dropped here, so free text from a reader can never become a category name in the shared file."""
    if not isinstance(v, dict): return None, 'not an object'
    if v.get('rubric') != RUBRIC: return None, 'older reading rules'
    if v.get('outcome') not in OUTCOMES: return None, 'no valid outcome'
    ct = v.get('correction_types') if isinstance(v.get('correction_types'), dict) else {}
    ct = {k: _int(ct[k]) for k, _ in CORR if _int(ct.get(k))}
    n = _int(v.get('corrections'))
    bs = _int(v.get('first_brief_score'))
    wc = 'assistant' if v.get('waste_cause') == 'claude' else v.get('waste_cause')
    at = [t for t in (v.get('advice_tags') or []) if isinstance(t, str) and t in dict(HABITS)]
    return dict(
        outcome=v['outcome'], kind=v.get('kind_of_work') if v.get('kind_of_work') in KINDS else 'other',
        topics=_int(v.get('topics')) or 1, split=_tri(v.get('should_have_split')),
        corrections=n if n is not None else sum(ct.values()), correction_types=ct,
        checked=v.get('result_checked') if v.get('result_checked') in CHECKED else 'cannot_tell',
        accepted=v.get('accepted') if v.get('accepted') in ACCEPTED else 'cannot_tell',
        rework=_int(v.get('rework_loops')) or 0, brief=bs if bs and 1 <= bs <= 5 else None, brief_gap=_tri(v.get('brief_gap_caused_rework')),
        vague=_int(v.get('vague_prompts')) or 0, waste=wc if wc in WASTE else 'none', smaller=_tri(v.get('smaller_model_candidate')),
        advice_tags=at, fix_tag=v.get('fix_tag') if v.get('fix_tag') in dict(FIXES) else None,
        middle_omitted=bool(v.get('middle_omitted')), confidence=v.get('confidence') if v.get('confidence') in ('high', 'medium', 'low') else 'medium',
        # free text: private report only
        advice=_strs(v.get('advice_for_user'), 2), fix=(_strs(v.get('fix_for_assistant') or v.get('fix_for_claude'), 1) or [''])[0],
        repeated=_strs(v.get('repeated_instructions'), 5, 160)), None

def load_verdicts(vdir):
    V = {}; bad = collections.Counter()
    if os.path.isdir(vdir):
        for f in os.listdir(vdir):
            if not f.endswith('.json'): continue
            try: v, why = clean_verdict(json.load(open(os.path.join(vdir, f), encoding='utf-8')))
            except Exception: v, why = None, 'not readable'
            if v: V[f[:-5]] = v
            else: bad[why] += 1
    return V, bad

def load_meta(mdir):
    M = {}
    if os.path.isdir(mdir):
        for f in os.listdir(mdir):
            try: M[f[:-5]] = json.load(open(os.path.join(mdir, f), encoding='utf-8'))
            except Exception: pass
    return M

def stale(s, M):
    """The session went on well after it was read."""
    m = M.get(s['id'])
    return bool(m and s['np'] > 1.25 * m.get('prompts', 0) + 2)


INSIGHTS = os.path.expanduser('~/.claude/usage-data/facets')
SUCCESS = dict(proactive_help='taking useful steps you did not have to ask for', fast_accurate_search='finding things quickly and accurately',
               good_explanations='explaining things clearly', multi_file_changes='changing many files at once',
               correct_code_edits='making correct edits', good_debugging='finding the cause of problems')

def builtin_insights(ids):
    """Claude Code's own /insights command leaves one small note per session; reuse the counts if they are there."""
    if not os.path.isdir(INSIGHTS): return None
    ok = collections.Counter(); n = 0
    for f in os.listdir(INSIGHTS):
        if not f.endswith('.json') or f[:-5] not in ids: continue
        try: v = json.load(open(os.path.join(INSIGHTS, f), encoding='utf-8'))
        except Exception: continue
        k = v.get('primary_success')
        n += 1; ok[k if k in SUCCESS else 'none'] += 1
    return dict(sessions=n, primary_success=dict(ok.most_common())) if n else None


# ---------- aggregate ----------
def lday(t):
    x = ts(t); return x.date().isoformat() if x else t[:10]

def period(S, a, b, limits=(), V=None, M=None):
    """Numbers for the days in [a, b): from the logs, and from the sessions read that started in those days."""
    H = [s for s in S if not s['sched']]
    cost = sum(v for s in S for d, v in s['byday'].items() if a <= d < b)
    pr = sum(v for s in H for (d, _), v in s['p_days'].items() if a <= d < b)
    big = sum(v for s in H for (d, hi), v in s['p_days'].items() if a <= d < b and hi)
    st = sum(v for s in H for d, v in s['s_days'].items() if a <= d < b)
    lim = [lday(t) for t, _ in limits if a <= lday(t) < b]
    P = dict(cost=round(cost), prompts=pr, prompts_long_share=round(100 * big / pr) if pr else 0,
             sessions=sum(1 for s in H if a <= s['start'].date().isoformat() < b), stops=st, stops_per_100=round(100 * st / pr, 1) if pr else 0,
             limit_hits=len(lim), limit_days=len(set(lim)),
             by_tool={k: round(sum(v for s in S if s['src'] == k for d, v in s['byday'].items() if a <= d < b)) for k in sorted({s['src'] for s in S})})
    R = [(s, V[s['id']]) for s in H if V and s['id'] in V and a <= s['start'].date().isoformat() < b]
    if R:
        vp = sum(((M or {}).get(s['id']) or {}).get('visible_prompts') or s['np'] for s, _ in R) or 1
        P.update(sessions_read=len(R), corrections_per_100=round(100 * sum(v['corrections'] for _, v in R) / vp, 1),
                 done=sum(v['outcome'] in ('finished', 'mostly finished') for _, v in R), split_sessions=sum(v['split'] is True for _, v in R))
    return P

def trend(S, limits, V, M, last, runs=()):
    """Two stretches of time to compare. If the analysis was run at least a week ago, the split is that day: since then
    against the same number of days before. Otherwise the last 30 days against the 30 before."""
    end = dt.date.fromisoformat(last) + dt.timedelta(days=1); since = None; n = 30
    old = sorted(r for r in runs if isinstance(r, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', r) and 7 <= (end - dt.date.fromisoformat(r)).days <= 120)
    if old: since = old[-1]; n = (end - dt.date.fromisoformat(since)).days
    d = lambda k: (end - dt.timedelta(days=k)).isoformat()
    return dict(since=since, days=n, before=period(S, d(2 * n), d(n), limits, V, M), after=period(S, d(n), d(0), limits, V, M))


def aggregate(S, V, M, limits, P, runs=()):
    C = collections.Counter
    H = [s for s in S if not s['sched']]
    tot = sum(s['cost'] for s in S); div = tot or 1e-9
    fam = C(); subfam = C(); eff = C(); unp = C()
    for s in S: fam.update(s['fam']); subfam.update(s['subfam']); eff.update(s['effort']); unp.update(s['unpriced'])
    srcs = sorted({s['src'] for s in H} or {s['src'] for s in S})
    tr = sum(s['tool_results'] for s in S)
    A = dict(tool='both' if len(srcs) > 1 else ('codex' if srcs == ['codex'] else 'claude-code'), version=VERSION,
             generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
             by_tool={k: dict(sessions=sum(1 for s in H if s['src'] == k), prompts=sum(s['np'] for s in H if s['src'] == k),
                              cost=round(sum(s['cost'] for s in S if s['src'] == k)), read=sum(1 for s in H if s['src'] == k and s['id'] in V)) for k in srcs},
             first=min(s['start'] for s in S).date().isoformat(), last=max(s['end'] for s in S).date().isoformat(),
             sessions=len(H), automated_runs=len(S) - len(H), prompts=sum(s['np'] for s in H),
             model_calls=sum(s['n_calls'] for s in S), active_hours=round(sum(s['active_min'] for s in S) / 60),
             cost=round(tot), unpriced_tokens={m: n for m, n in unp.most_common()},
             prices=dict(as_of=P.as_of, from_own_logs=sorted(m for m, h in P.how.items() if h != 'table')),
             long_history_cost=round(sum(s['excess'] for s in S)), cold_restart_cost=round(sum(s['cold'] for s in S)),
             cold_restarts=sum(s['cold_n'] for s in S), compactions=sum(s['compactions'] for s in S),
             interrupts=sum(sum(s['s_days'].values()) for s in H), tool_results=tr,
             tool_error_rate=round(100 * sum(s['tool_errors'] for s in S) / tr, 1) if tr else None)
    A['long_history_share'] = round(100 * A['long_history_cost'] / div)
    A['stops_per_100'] = round(100 * A['interrupts'] / A['prompts'], 1) if A['prompts'] else 0
    byctx = C(); pctx = C(); plong = 0
    for s in S: byctx.update(s['byctx'])
    for s in H:
        pctx.update(s['p_ctx']); plong += sum(v for (_, hi), v in s['p_days'].items() if hi)
    A['cost_by_context'] = {b: round(byctx[b]) for b in CTXB}
    A['prompts_by_context'] = {b: pctx[b] for b in CTXB}
    A['prompts_long_share'] = round(100 * plong / max(1, sum(pctx.values())))
    top = sorted(H, key=lambda s: -s['cost'])
    A['top10_share'] = round(100 * sum(s['cost'] for s in top[:10]) / div)
    bk = [('1-2', 1, 2), ('3-20', 3, 20), ('21-100', 21, 100), ('101+', 101, 10**9)]
    A['by_length'] = [dict(prompts=n, sessions=sum(1 for s in H if a <= s['np'] <= b),
                           cost=round(sum(s['cost'] for s in H if a <= s['np'] <= b))) for n, a, b in bk]
    A['model_cost'] = {f: round(v) for f, v in fam.most_common() if v >= 0.5}
    A['effort_cost'] = {f: round(v) for f, v in eff.most_common() if v >= 0.5}
    sub = sum(s['sub_cost'] for s in S)
    A['helper_cost'] = round(sub); A['helper_share'] = round(100 * sub / div)
    A['helper_model_cost'] = {f: round(v) for f, v in subfam.most_common() if v >= 0.5}
    A['helper_smaller_model_scenario'] = round(sub - sum(s['sub_down'] for s in S))
    A['review_cost'] = round(sum(s['review_cost'] for s in S))
    lk = C(k for _, k in limits)
    A['limit_hits'] = dict(total=len(limits), days=len({t[:10] for t, _ in limits}), by_kind=dict(lk),
                           by_month=dict(sorted(C(t[:7] for t, _ in limits).items())))
    end = dt.date.fromisoformat(A['last']) + dt.timedelta(days=1)
    d = lambda n: (end - dt.timedelta(days=n)).isoformat()
    A['last_30_days'] = period(S, d(30), d(0), limits, V, M); A['previous_30_days'] = period(S, d(60), d(30), limits, V, M)
    A['trend'] = trend(S, limits, V, M, A['last'], runs)
    A['limit_days'] = dict(sorted(C(lday(t) for t, _ in limits).items()))
    ms = []; y, m = int(A['first'][:4]), int(A['first'][5:7])
    while f'{y:04d}-{m:02d}' <= A['last'][:7]:            # every calendar month in the logs; the first and the current one may be incomplete
        a0 = f'{y:04d}-{m:02d}-01'; y, m = (y + 1, 1) if m == 12 else (y, m + 1); b0 = f'{y:04d}-{m:02d}-01'
        x = period(S, a0, b0, limits, V, M); x['month'] = a0[:7]; x['partial'] = a0 < A['first'] or b0 > d(0); ms.append(x)
    A['monthly'] = ms
    mon = lambda d: (dt.date.fromisoformat(d) - dt.timedelta(days=dt.date.fromisoformat(d).weekday())).isoformat()
    wk = collections.defaultdict(lambda: [0.0, 0])
    for s in S:
        for d, v in s['byday'].items(): wk[mon(d)][0] += v
        if not s['sched']:
            for (d, _), v in s['p_days'].items(): wk[mon(d)][1] += v
    w = dt.date.fromisoformat(mon(A['first'])); A['weekly'] = []
    while w.isoformat() <= A['last']:
        k = w.isoformat(); A['weekly'].append(dict(week=k, cost=round(wk[k][0]), prompts=wk[k][1])); w += dt.timedelta(days=7)
    A['limit_weeks'] = dict(C(mon(t[:10]) for t, _ in limits))
    A['builtin_insights'] = builtin_insights({s['id'] for s in S if s['src'] == 'claude'})

    R = [(s, V[s['id']]) for s in H if s['id'] in V]
    A['reading'] = None
    if R:
        n = len(R); rc = sum(s['cost'] for s, _ in R)
        vis = lambda s: (M.get(s['id']) or {}).get('visible_prompts') or s['np']
        pr = sum(vis(s) for s, _ in R) or 1
        corr = C()
        for _, v in R: corr.update(v['correction_types'])
        ncorr = sum(v['corrections'] for _, v in R)
        oc = C(v['outcome'] for _, v in R)
        rnd = [(s, v) for s, v in R if (M.get(s['id']) or {}).get('sample') == 'random']
        kinds = collections.defaultdict(lambda: dict(sessions=0, cost=0.0, finished=0, done=0, corrections=0, prompts=0))
        for s, v in R:
            k = kinds[v['kind']]; k['sessions'] += 1; k['cost'] += s['cost']; k['finished'] += v['outcome'] == 'finished'
            k['done'] += v['outcome'] in ('finished', 'mostly finished'); k['corrections'] += v['corrections']; k['prompts'] += vis(s)
        bs = [v['brief'] for _, v in R if v['brief']]
        small = [(s, v) for s, v in R if v['smaller']]
        A['reading'] = dict(
            rubric=RUBRIC, sessions_read=n, eligible=sum(1 for s in H if s['np'] >= 1),
            sample=dict(costliest=n - len(rnd), random=len(rnd)), cost_covered_share=round(100 * rc / div), prompts_read=pr,
            middle_omitted=sum(v['middle_omitted'] for _, v in R), low_confidence=sum(v['confidence'] == 'low' for _, v in R),
            outcome={k: oc[k] for k in OUTCOMES if oc[k]},
            outcome_random={k: c for k, c in ((k, sum(v['outcome'] == k for _, v in rnd)) for k in OUTCOMES) if c},
            corrections=ncorr, corrections_per_100=round(100 * ncorr / pr, 1),
            corrections_by_cause={k: corr[k] for k, _ in CORR if corr[k]},
            corrections_user_side=sum(corr[k] for k in USER_SIDE), corrections_assistant_side=sum(v for k, v in corr.items() if k not in USER_SIDE),
            checked={k: c for k, c in ((k, sum(v['checked'] == k for _, v in R)) for k in CHECKED) if c},
            accepted={k: c for k, c in ((k, sum(v['accepted'] == k for _, v in R)) for k in ACCEPTED) if c},
            rework_loops=sum(v['rework'] for _, v in R), rework_sessions=sum(v['rework'] > 0 for _, v in R),
            brief_gap_sessions=sum(v['brief_gap'] is True for _, v in R), brief_judged=sum(v['brief_gap'] is not None for _, v in R),
            brief_scores={str(k): bs.count(k) for k in range(1, 6)},
            vague_prompts=sum(v['vague'] for _, v in R),
            split_sessions=sum(v['split'] is True for _, v in R),
            repeated_sessions=sum(bool(v['repeated']) for _, v in R),
            waste_cause={k: c for k, c in ((k, sum(v['waste'] == k for _, v in R)) for k in WASTE) if c},
            smaller_model_candidates=dict(sessions=len(small), cost=round(sum(s['cost'] for s, _ in small))),
            work_mix={k: dict(sessions=v['sessions'], cost=round(v['cost']), finished=v['finished'], done=v['done'], corrections=v['corrections'], prompts=v['prompts'])
                      for k, v in sorted(kinds.items(), key=lambda x: -x[1]['cost'])},
            habit_themes=dict(sum((C(v['advice_tags']) for _, v in R), C())),
            assistant_fix_themes=dict(C(v['fix_tag'] for _, v in R if v['fix_tag'])))
    return A, R


# ---------- language ----------
LANG = 'hr'
SHARE = 'ai-usage-summary.json'      # set in main()
AIMODE = 'claude'                  # 'claude', 'codex' or 'both': whose sessions are in the report; set in main()
def ai_name(): return dict(claude='Claude Code', codex='Codex', both=('Claude Code i Codex' if LANG == 'hr' else 'Claude Code and Codex'))[AIMODE]
def L(en, hr):
    """Texts say "the assistant" so they fit either tool; §AI§ marks a spot that gets the tool's name."""
    return (hr if LANG == 'hr' else en).replace('§AI§', ai_name())
TR = {
    'Misunderstood the request': 'Krivo shvaćen zahtjev', 'Style or voice': 'Stil ili ton', 'Wrong or unverified fact': 'Netočan ili neprovjeren podatak',
    'Overbuilt or too long': 'Preopširno ili predugo', 'Chose a wrong approach': 'Krivo odabran pristup', 'Did not check own work': 'Nije provjerio vlastiti rad',
    'Did not follow an instruction already given': 'Nije slijedio već danu uputu', 'Acted when it should have asked': 'Radio je kad je trebao pitati',
    'Asked when it should have acted': 'Pitao je kad je trebao raditi', 'The person changed what they wanted': 'Promijenili ste što želite', 'Other': 'Ostalo',
    'Say the result you want and how you will know it is done': 'Reći koji rezultat želite i po čemu ćete znati da je zadatak dovršen',
    'Ask how the result was checked before accepting it': 'Prije prihvaćanja pitati kako je rezultat provjeren',
    'Start a new session when the topic changes': 'Nova sesija kad se tema promijeni',
    'Give the files, links or examples': 'Dati datoteke, poveznice ili primjere', 'Say how long or how big it may be': 'Reći koliko smije trajati ili koliko biti veliko',
    'Ask or outline before building big': 'Prije veće izrade pitati ili dati plan', 'Check its own work and facts': 'Provjeriti vlastiti rad i podatke',
    'Keep it short and simple': 'Kratko i jednostavno', 'Follow saved rules and instructions already given': 'Držati se spremljenih pravila i već danih uputa',
    'product build': 'izrada proizvoda', 'data analysis': 'analiza podataka', 'research': 'istraživanje', 'writing/content': 'pisanje i sadržaj', 'design/media': 'dizajn, slika i video',
    'workshop/teaching': 'radionice i poduka', 'email/admin': 'e-pošta i administracija', 'personal': 'osobno', 'other': 'ostalo',
    'finished': 'dovršeno', 'mostly finished': 'uglavnom dovršeno', 'partly': 'djelomično', 'abandoned': 'napušteno', 'unclear': 'ne može se procijeniti', 'not read': 'nije pročitano',
    'Monthly spend limit': 'Mjesečno ograničenje potrošnje', 'Out of usage credits': 'Potrošeni krediti', 'Weekly limit': 'Tjedno ograničenje',
    'Session limit': 'Ograničenje sesije', 'Limit for one model': 'Ograničenje za jedan model', 'Usage limit': 'Ograničenje korištenja',
    'yes': 'da', 'no': 'ne', 'not_needed': 'nije bilo potrebno', 'cannot_tell': 'ne može se procijeniti',
}
def tl(s): return TR.get(s, s) if LANG == 'hr' else s
def nf(v):
    if isinstance(v, float) and not v.is_integer(): t = f'{v:,.1f}'
    else: t = f'{int(v):,}'
    return t.replace(',', ' ').replace('.', ',').replace(' ', '.') if LANG == 'hr' else t
def money(v): return f'{nf(round(v))} $' if LANG == 'hr' else f'${nf(round(v))}'
def pc(v): return f'{nf(v)} %' if LANG == 'hr' else f'{nf(v)}%'
def date(d):
    y, m, dd = d.split('-'); return f'{int(dd)}.{int(m)}.{y}.' if LANG == 'hr' else d
def dana(n): return 'danu' if n % 10 == 1 and n % 100 != 11 else 'dana'
def of(a, b): return L(f'{nf(a)} of {nf(b)}', f'{nf(a)} od {nf(b)}')
SUCCESS_HR = dict(proactive_help='sam napravi korisne korake koje niste morali tražiti', fast_accurate_search='brzo i točno pronalazi stvari',
                  good_explanations='jasno objašnjava', multi_file_changes='mijenja više datoteka odjednom',
                  correct_code_edits='radi točne izmjene', good_debugging='pronalazi uzrok problema')


# ---------- what the evidence supports ----------
def signals(A):
    """Patterns with enough evidence to say something about. One place for the thresholds, used by the person's
    report and by the team view. score = how much of the evidence shows the pattern (0 to 1); that is the ranking."""
    r = A.get('reading'); out = {}
    if r:
        n = r['sessions_read']
        g, j = r['brief_gap_sessions'], r['brief_judged']
        if g >= 2 and g >= 0.1 * max(1, j): out['brief'] = dict(group='you', score=g / max(1, j), a=g, b=j)
        no, yes = r['checked'].get('no', 0), r['checked'].get('yes', 0)
        if no >= 2 and no >= 0.15 * (no + yes): out['evidence'] = dict(group='you', score=no / (no + yes), a=no, b=no + yes)
        sp = r['split_sessions']
        if sp >= 2 and sp >= 0.15 * n: out['split'] = dict(group='you', score=sp / n, a=sp, b=n)
        rp = r['repeated_sessions']
        if rp >= 2 and rp >= 0.1 * n: out['rules'] = dict(group='you', score=rp / n, a=rp, b=n)
        for k, c in sorted(r['assistant_fix_themes'].items(), key=lambda x: -x[1]):
            if k != 'other' and c >= 2 and c >= 0.1 * n: out['fix:' + k] = dict(group='assistant', score=c / n, a=c, b=n)
    if 'split' not in out and A['prompts_long_share'] > 25: out['split'] = dict(group='you', score=A['prompts_long_share'] / 100, a=None, b=None)
    if (A.get('interrupts') or 0) >= 10 and (A.get('stops_per_100') or 0) >= 10: out['stops'] = dict(group='you', score=min(1, A['stops_per_100'] / 40), a=None, b=None)
    if A['helper_share'] > 25: out['helpers'] = dict(group='setup', score=A['helper_share'] / 100)
    if A['limit_hits']['total'] >= 3: out['limits'] = dict(group='setup', score=min(1, A['limit_hits']['days'] / 30))
    if A['tool_error_rate'] is not None and A['tool_error_rate'] > 8: out['tools'] = dict(group='setup', score=A['tool_error_rate'] / 100)
    if A['cost'] and A['cold_restart_cost'] > 0.03 * A['cost']: out['cold'] = dict(group='setup', score=A['cold_restart_cost'] / A['cost'])
    return out

RULE_TEXT = dict(
    ask_first=('Before a larger build, outline the plan in a few lines and wait for my go-ahead.', 'Prije veće izrade ukratko opiši plan i pričekaj moju potvrdu.'),
    verify=('Before you say something is done, check the result and tell me how you checked it.', 'Prije nego kažeš da je nešto gotovo, provjeri rezultat i napiši kako si ga provjerio.'),
    shorter=('Keep answers short. Do not add what I did not ask for.', 'Odgovaraj kratko. Ne dodaji ono što nisam tražio.'),
    saved_rules=('At the start of every task, read my saved rules and keep to them. An instruction I gave once holds until I change it.', 'Na početku svakog zadatka pročitaj moja spremljena pravila i drži ih se. Uputa koju sam jednom dao vrijedi dok je ne promijenim.'))

def advice(A):
    """One item per pattern in signals(): title, why (the person's own counts), what to do, how to tell it worked."""
    r = A.get('reading'); out = []; lab = dict(FIXES)
    for k, s in signals(A).items():
        d = dict(key=k, group=s['group'], score=s['score'], check='')
        if k == 'brief':
            d.update(title=L('Say the result you want and how you will know it is done', 'U prvoj poruci recite koji rezultat želite i po čemu ćete znati da je zadatak dovršen'),
                     why=L(f"In {of(s['a'], s['b'])} sessions where it could be judged, something missing from the first message led to rework later.",
                           f"U {of(s['a'], s['b'])} sesija u kojima se to moglo procijeniti, nešto što je nedostajalo u prvoj poruci kasnije je dovelo do ponovnog rada."),
                     do=L('For your next larger task, put four things in the first message: the result you want, who it is for, what you already have (files, links), and one check that tells you it is done.',
                          'Kod idućeg većeg zadatka u prvu poruku stavite četiri stvari: koji rezultat želite, za koga je, što već imate (datoteke, poveznice) i jednu provjeru po kojoj ćete znati da je gotovo.'),
                     check=L('Fewer rounds of "that is not what I meant" on similar tasks.', 'Manje krugova „nisam to mislio” na sličnim zadacima.'))
        elif k == 'evidence':
            d.update(title=L('Ask how the result was checked before you accept it', 'Prije nego prihvatite rezultat, pitajte kako je provjeren'),
                     why=L(f"In {of(s['a'], s['b'])} sessions where it could be judged, the work was called done without the result being checked.",
                           f"U {of(s['a'], s['b'])} sesija u kojima se to moglo procijeniti, posao je proglašen gotovim, a rezultat nije provjeren."),
                     do=L('Before accepting, write: "show me how you checked this". A check that was run counts; a check that was only suggested does not.',
                          'Prije prihvaćanja napišite: „pokaži kako si ovo provjerio”. Vrijedi provjera koja je stvarno napravljena, ne ona koja je samo predložena.'),
                     check=L('Fewer problems found after the work was called finished.', 'Manje problema otkrivenih nakon što je posao proglašen gotovim.'))
        elif k == 'split':
            w = L(f"In {of(s['a'], s['b'])} sessions read, unrelated tasks were mixed in one session. ", f"U {of(s['a'], s['b'])} pročitanih sesija u jednoj su se sesiji miješali nepovezani zadaci. ") if s.get('a') else ''
            w += L(f"{pc(A['prompts_long_share'])} of your prompts were typed into a very long session, where the assistant re-reads the whole history on every message.",
                   f"{pc(A['prompts_long_share'])} vaših poruka upisano je u vrlo dugu sesiju, u kojoj asistent kod svake poruke iznova čita cijelu povijest.")
            d.update(title=L('Start a new session when the topic changes', 'Kad se tema promijeni, otvorite novu sesiju'), why=w,
                     do=L('When you move to an unrelated goal, ask for a handover note (decisions made, files that matter, checks done, open questions, next step) and open a new session with it.',
                          'Kad prelazite na nepovezan cilj, zatražite bilješku za nastavak (donesene odluke, važne datoteke, napravljene provjere, otvorena pitanja, sljedeći korak) i s njom otvorite novu sesiju.'),
                     check=L('A smaller share of prompts typed into very long sessions in the next report.', 'Manji udio poruka upisanih u vrlo duge sesije u idućem izvještaju.'))
        elif k == 'stops':
            d.update(title=L('Ask for a short plan first, so you do not have to stop it midway', 'Prvo zatražite kratak plan, da ga ne morate zaustavljati usred posla'),
                     why=L(f"You stopped the assistant mid-answer {nf(A['interrupts'])} times, {nf(A['stops_per_100'])} per 100 prompts. That usually means it set off in a direction you did not want.", f"Asistenta ste usred odgovora zaustavili {nf(A['interrupts'])} puta, {nf(A['stops_per_100'])} na 100 poruka. To obično znači da je krenuo u smjeru koji niste htjeli."),
                     do=L('Before a larger task write: "first tell me in three lines what you will do, then wait". Correct the plan, then let it run.', 'Prije većeg zadatka napišite: „prvo mi u tri retka reci što ćeš napraviti, pa pričekaj”. Ispravite plan, pa ga pustite da radi.'),
                     check=L('Fewer stops per 100 prompts in the next report.', 'Manje zaustavljanja na 100 poruka u idućem izvještaju.'))
        elif k == 'rules':
            d.update(title=L('Save the instructions you keep repeating', 'Spremite upute koje ponavljate'),
                     why=L(f"In {of(s['a'], s['b'])} sessions read you had to give the same instruction more than once.", f"U {of(s['a'], s['b'])} pročitanih sesija istu ste uputu morali dati više puta."),
                     do=L('Pick the ones that always hold from the list below and ask the assistant to save them as standing rules.', 'S popisa niže odaberite one koje uvijek vrijede i recite asistentu da ih spremi kao stalna pravila.'),
                     check=L('You stop typing the same instruction.', 'Istu uputu više ne morate tipkati.'))
        elif k.startswith('fix:'):
            t = k[4:]
            d.update(title=tl(lab[t]), rule=L(*RULE_TEXT[t]),
                     why=L(f"In {of(s['a'], s['b'])} sessions read, this was the main thing the assistant should have done differently.", f"U {of(s['a'], s['b'])} pročitanih sesija ovo je bila glavna stvar koju je asistent trebao napraviti drugačije."),
                     do=L('Save the sentence below as a standing instruction.', 'Rečenicu ispod spremite kao stalnu uputu.'))
        elif k == 'helpers':
            sc = A['helper_smaller_model_scenario']
            w = L(f"Helper agents (parts of the work the assistant hands to other copies of itself) account for {pc(A['helper_share'])} of estimated use.", f"Na pomoćne agente (dijelove posla koje asistent podijeli drugim primjercima sebe) otpada {pc(A['helper_share'])} procijenjene potrošnje.")
            if sc > 0.03 * A['cost']: w += L(f" As a scenario: the same work on a smaller model would come to about {money(sc)} less. Whether the quality holds has to be tried.", f" Kao scenarij: isti posao na manjem modelu iznosio bi oko {money(sc)} manje. Drži li kvaliteta, treba isprobati.")
            d.update(title=L('Try a smaller model for helper agents', 'Isprobajte manji model za pomoćne agente'), why=w,
                     do=L('Tell the assistant to use a smaller model for searching, reading and checking, and keep the large one for judgement.', 'Recite asistentu da za pretraživanje, čitanje i provjere koristi manji model, a veliki ostavi za prosudbu.'),
                     check=L('The same results with a smaller helper share.', 'Isti rezultati uz manji udio pomoćnih agenata.'))
        elif k == 'limits':
            Lh = A['limit_hits']; kinds = ', '.join(f"{tl(x).lower()}: {c}" for x, c in sorted(Lh['by_kind'].items(), key=lambda x: -x[1]))
            d.update(title=L('Fit your work to the limits of your plan', 'Prilagodite rad ograničenjima paketa'),
                     why=L(f"You ran into a usage limit {Lh['total']} times on {Lh['days']} days ({kinds}).", f"Na ograničenje ste naišli {Lh['total']} puta u {Lh['days']} {dana(Lh['days'])} ({kinds})."),
                     do=L('Very long sessions and large helper agents use the allowance fastest. Change those first, then look at the plan size.', 'Najbrže ga troše vrlo duge sesije i veliki pomoćni agenti. Prvo promijenite to, a tek onda razmislite o većem paketu.'))
        elif k == 'tools':
            d.update(title=L('Fix the tools that keep failing', 'Popravite alate koji stalno padaju'),
                     why=L(f"{pc(A['tool_error_rate'])} of tool calls ended in an error.", f"{pc(A['tool_error_rate'])} poziva alata završilo je greškom."),
                     do=L('Ask the assistant which commands fail again and again, and fix the setup or permissions once.', 'Pitajte asistenta koje naredbe stalno padaju i jednom popravite postavke ili dozvole.'))
        elif k == 'cold':
            d.update(title=L('After a long break, continue from a handover note', 'Nakon duže pauze nastavite iz bilješke za nastavak'),
                     why=L(f"{nf(A['cold_restarts'])} times you came back to a large session after more than an hour and its history had to be loaded again (about {money(A['cold_restart_cost'])}).", f"{nf(A['cold_restarts'])} puta ste se nakon više od sat vremena vratili u veliku sesiju, pa se njezina povijest morala učitati iznova (oko {money(A['cold_restart_cost'])})."),
                     do=L('If the earlier context is no longer needed, start a new session from a handover note.', 'Ako vam raniji kontekst više ne treba, krenite u novoj sesiji iz bilješke za nastavak.'))
        out.append(d)
    out.sort(key=lambda x: -x['score'])
    return out

def next_week(adv):
    """Three different things to try, the person's own habits first."""
    pick = [a for a in adv if a['group'] == 'you'][:3]
    for g in ('setup', 'assistant'):
        pick += [a for a in adv if a['group'] == g][:3 - len(pick)]
    return pick[:3]

def working(A):
    r = A.get('reading'); out = []
    if r:
        n = r['sessions_read']; done = r['outcome'].get('finished', 0) + r['outcome'].get('mostly finished', 0)
        if n >= 5 and done >= 0.85 * n:
            out.append(L(f"You get work over the line: {of(done, n)} sessions read ended finished or mostly finished.", f"Posao dovodite do kraja: {of(done, n)} pročitanih sesija završilo je dovršeno ili uglavnom dovršeno."))
        yes, no = r['checked'].get('yes', 0), r['checked'].get('no', 0)
        if yes >= 5 and yes >= 0.7 * (yes + no):
            out.append(L(f"Results get checked: in {of(yes, yes + no)} sessions where it could be judged, the result was checked before it was called done.", f"Rezultati se provjeravaju: u {of(yes, yes + no)} sesija u kojima se to moglo procijeniti rezultat je provjeren prije nego je proglašen gotovim."))
        j = r['brief_judged']
        if j >= 5 and r['brief_gap_sessions'] <= 0.1 * j:
            out.append(L(f"Your first messages carry what is needed: a gap in the first message caused rework in only {of(r['brief_gap_sessions'], j)} sessions.", f"Vaše prve poruke sadrže što treba: praznina u prvoj poruci dovela je do ponovnog rada u samo {of(r['brief_gap_sessions'], j)} sesija."))
    bi = A.get('builtin_insights')
    if bi:
        k, n = next(iter(bi['primary_success'].items()))
        if k in SUCCESS and n >= 3:
            out.append(L(f"From Claude Code's own notes (a separate, smaller sample): in {of(n, bi['sessions'])} sessions the main benefit was {SUCCESS[k]}.", f"Iz bilješki samog Claude Codea (zaseban, manji uzorak): u {of(n, bi['sessions'])} sesija glavna je korist bila to što asistent {SUCCESS_HR[k]}."))
    if A['prompts'] >= 20 and A['prompts_long_share'] < 10:
        out.append(L(f"You rarely work in very long sessions: {pc(A['prompts_long_share'])} of prompts.", f"Rijetko radite u vrlo dugim sesijama: {pc(A['prompts_long_share'])} poruka."))
    return out[:4]

def coverage(A):
    r = A.get('reading')
    if not r: return L('No sessions have been read yet, so this report has numbers from the logs only.', 'Još nijedna sesija nije pročitana, pa su u ovom izvještaju samo brojke iz zapisa.')
    s = r['sample']
    t = L(f"Read: {of(r['sessions_read'], r['eligible'])} sessions. {nf(s['costliest'])} were picked because they used the most, {nf(s['random'])} at random. Findings below describe the sessions read, not all of your work.",
          f"Pročitano: {of(r['sessions_read'], r['eligible'])} sesija. Njih {nf(s['costliest'])} odabrano je jer su potrošile najviše, a {nf(s['random'])} nasumično. Nalazi u nastavku opisuju pročitane sesije, a ne sav vaš rad.")
    bt = A.get('by_tool') or {}
    if len(bt) > 1: t += L(' Of the sessions read: ', ' Od pročitanih: ') + ', '.join(f"{dict(claude='Claude Code', codex='Codex')[k]} {nf(v.get('read', 0))}" for k, v in bt.items()) + '.'
    if r['middle_omitted']: t += L(f" In {nf(r['middle_omitted'])} very long sessions the middle was left out.", f" U {nf(r['middle_omitted'])} vrlo dugih sesija sredina je izostavljena.")
    return t


# ---------- is it getting better; is the plan used ----------
PLANS = {}

def load_plans(paths):
    """Monthly plan prices from prices.json (the output folder's own copy first)."""
    global PLANS
    for p in paths:
        try: j = json.load(open(p, encoding='utf-8')).get('plans')
        except Exception: continue
        if isinstance(j, dict): PLANS = j; return

def trend_rows(t):
    """Rows for the before/after table: (key, label, before, after, verdict). verdict is 'better', 'worse', 'same',
    or None for numbers that are neither good nor bad (how much was used)."""
    if not t: return []
    b, a = t.get('before') or {}, t.get('after') or {}
    if not b.get('prompts') or not a.get('prompts'): return []
    rows = []
    def add(key, label, fmt, better, small, x=None, y=None, floor=0):
        x = b.get(key) if x is None else x; y = a.get(key) if y is None else y
        if x is None or y is None: return
        rows.append((key, label, fmt(x), fmt(y), judge(x, y, better, small, floor), x, y))
    add('prompts', L('Your prompts', 'Vaše poruke'), nf, 0, 0)
    add('cost', L('Estimated value of use', 'Procijenjena vrijednost korištenja'), money, 0, 0)
    add('prompts_long_share', L('Prompts typed into a very long session', 'Poruke upisane u vrlo dugu sesiju'), pc, -1, 3)
    add('stops_per_100', L('Times the assistant was stopped mid-answer, per 100 prompts', 'Zaustavljanja asistenta usred odgovora, na 100 poruka'), nf, -1, 1)
    add('limit_hits', L('Usage limit hits', 'Nailasci na ograničenje'), nf, -1, 2, floor=3)
    nb, na = b.get('sessions_read') or 0, a.get('sessions_read') or 0
    if nb >= 3 and na >= 3:
        rd = L(f' (sessions read: {nb} and {na})', f' (pročitanih sesija: {nb} i {na})')
        add('corrections_per_100', L('Corrections of the assistant per 100 prompts', 'Ispravci asistenta na 100 poruka') + rd, nf, -1, 0.5)
        add('done_share', L('Sessions that ended finished or mostly finished', 'Sesije koje su završile dovršeno ili uglavnom dovršeno') + rd, pc, 1, 5, round(100 * b['done'] / nb), round(100 * a['done'] / na))
    return rows

def judge(x, y, better, small, floor=0):
    """better, worse or same. floor: below this level on both sides the number is too small to call (one limit hit more is not a trend)."""
    if not better: return None
    if max(x, y) < floor: return 'same'
    return 'same' if abs(y - x) < small or abs(y - x) < 0.1 * max(abs(x), abs(y)) else ('better' if (y - x) * better > 0 else 'worse')

def month_metrics():
    return [('prompts_long_share', L('Prompts typed into a very long session', 'Poruke upisane u vrlo dugu sesiju'), pc, -1, 3, 0),
            ('corrections_per_100', L('Corrections of the assistant per 100 prompts', 'Ispravci asistenta na 100 poruka'), nf, -1, 0.5, 0),
            ('done_share', L('Sessions read that ended finished or mostly finished', 'Pročitane sesije koje su završile dovršeno ili uglavnom dovršeno'), pc, 1, 5, 0),
            ('stops_per_100', L('Times the assistant was stopped, per 100 prompts', 'Zaustavljanja asistenta na 100 poruka'), nf, -1, 1, 0),
            ('limit_hits', L('Usage limit hits', 'Nailasci na ograničenje'), nf, -1, 2, 3),
            ('prompts', L('Your prompts', 'Vaše poruke'), nf, 0, 0, 0),
            ('cost', L('Estimated value of use', 'Procijenjena vrijednost korištenja'), money, 0, 0, 0)]

def arrow(x, y): return '↑' if y > x else '↓' if y < x else '→'

def month_series(ms, key):
    """One value per month, None where there is nothing to go on (no prompts; fewer than three sessions read)."""
    out = []
    for x in ms:
        n = x.get('sessions_read') or 0
        if key == 'done_share': out.append(round(100 * x['done'] / n) if n >= 3 else None)
        elif key == 'corrections_per_100': out.append(x.get(key) if n >= 3 else None)
        elif key in ('prompts', 'cost', 'limit_hits'): out.append(x.get(key) or 0)
        else: out.append(x.get(key) if x.get('prompts') else None)
    return out

def month_pair(ms, vals):
    """The two months to compare: the last two complete months that have a value; if there are not two, the last two with a value."""
    full = [i for i, x in enumerate(ms) if not x.get('partial') and vals[i] is not None]
    if len(full) < 2: full = [i for i in range(len(ms)) if vals[i] is not None]
    return (full[-2], full[-1]) if len(full) >= 2 else None

def mname(m): return month(m + '-01')

def monthly_block(A):
    ms = A.get('monthly') or []
    if len(ms) < 3: return ''
    cards = []
    for key, label, fmt, better, small, floor in month_metrics():
        vals = month_series(ms, key); pr = month_pair(ms, vals)
        if not pr: continue
        i, j = pr; v = judge(vals[i], vals[j], better, small, floor)
        tips = [f"{mname(x['month'])} {x['month'][:4]}: {fmt(vals[k]) if vals[k] is not None else L('too little to go on', 'premalo podataka')}" + (L(' (month not complete)', ' (mjesec nije potpun)') if x.get('partial') else '') for k, x in enumerate(ms)]
        word = dict(better=L('better', 'bolje'), worse=L('worse', 'lošije'), same=L('about the same', 'otprilike isto'))
        st = f"{arrow(vals[i], vals[j])} " + (word[v] + ' · ' if v else '') + f"{mname(ms[i]['month'])} {fmt(vals[i])}"
        cards.append(viz.metric(fmt(vals[j]), label, dict(better='good', worse='warn').get(v, ''), st,
                                viz.monthbars(vals, tips, j, {k for k, x in enumerate(ms) if x.get('partial')}, (mname(ms[0]['month']), mname(ms[-1]['month']))), mname(ms[j]['month'])))
    if not cards: return ''
    return viz.fig(f"<h2>{L('Month by month', 'Mjesec po mjesec')}</h2><p class='h2sub'>" +
                   L('The large number is the last complete month, compared with the month before. Each bar is one month; pale bars are months that are not complete (the first and the current one). Rows from reading appear only for months with at least three sessions read.', 'Veliki broj je zadnji potpuni mjesec, u usporedbi s mjesecom prije. Svaki stupac je jedan mjesec; blijedi stupci su nepotpuni mjeseci (prvi i tekući). Mjere iz čitanja prikazuju se samo za mjesece s barem tri pročitane sesije.') +
                   ('' if (A.get('trend') or {}).get('since') else L(' Run the analysis again in two or three weeks and the report will also show what changed since today.', ' Pokrenite analizu ponovno za dva do tri tjedna pa će izvještaj pokazati i što se promijenilo od danas.')) +
                   "</p><div class='score'>" + ''.join(cards) + '</div>', 'months')

def verdict_html(v):
    if not v: return ''
    return f"<span class='dl {v}'>{dict(better=L('better', 'bolje'), worse=L('worse', 'lošije'), same=L('about the same', 'otprilike isto'))[v]}</span>"

def trend_heads(t):
    if t.get('since'): return L(f"The {t['days']} days before", f"{t['days']} dana prije"), L(f"Since the last report ({date(t['since'])})", f"Od prošlog izvještaja ({date(t['since'])})")
    return L('The 30 days before', '30 dana prije'), L('Last 30 days', 'Zadnjih 30 dana')

def trend_block(A):
    t = A.get('trend'); rows = trend_rows(t)
    if not rows: return ''
    hb, ha = trend_heads(t)
    sub = (L('From the day of your last report until now, against the same number of days before it.', 'Od dana prošlog izvještaja do danas, u usporedbi s jednako dugim razdobljem prije njega.') if t.get('since') else
           L('Run the analysis again in two or three weeks: this table will then compare the time since today with the time before, so you see whether the changes helped.', 'Pokrenite analizu ponovno za dva do tri tjedna: tablica će tada usporediti razdoblje od danas s razdobljem prije, pa ćete vidjeti jesu li promjene pomogle.'))
    return viz.fig(f"<h2>{L('Is it getting better', 'Ide li nabolje')}</h2><p class='h2sub'>{sub}</p><div class='wrap'><table><tr><th></th><th class='r'>{E(hb)}</th><th class='r'>{E(ha)}</th><th></th></tr>" +
                   ''.join(f"<tr><td>{E(l)}</td><td class='r'>{E(x)}</td><td class='r'>{E(y)}</td><td>{verdict_html(v)}</td></tr>" for _, l, x, y, v, *_ in rows) + '</table></div>', 'before-after')

WEEKDAYS = dict(en=['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'], hr=['ponedjeljak', 'utorak', 'srijeda', 'četvrtak', 'petak', 'subota', 'nedjelja'])

def calendar_of(days, end, weeks=26, cell=13):
    wd = [x[0].upper() if i % 2 == 0 and i < 5 else '' for i, x in enumerate(WEEKDAYS[LANG])]
    return viz.calendar(days, end, weeks, month, wd, L('limit hits', 'nailazaka na ograničenje'), cell)

def limit_calendar(A):
    days = A.get('limit_days') or {}
    if not days: return ''
    wk = collections.Counter()
    for d, n in days.items(): wk[dt.date.fromisoformat(d).weekday()] += n
    tot = sum(wk.values()); k, c = wk.most_common(1)[0]
    note = L(f" Most often on a {WEEKDAYS['en'][k]}: {of(c, tot)}.", f" Najčešće: {WEEKDAYS['hr'][k]} ({of(c, tot)}).") if tot >= 4 and c >= 0.35 * tot else ''
    return viz.fig(f"<h3>{L('Days on which you hit a usage limit', 'Dani u kojima ste naišli na ograničenje')}</h3>" + calendar_of(days, A['last']) +
                   "<p class='note'>" + L('Last 26 weeks, one square per day; the darker, the more hits that day.', 'Zadnjih 26 tjedana, jedan kvadrat po danu; što je tamniji, to je tog dana bilo više nailazaka.') + note + '</p>', 'limit-days')

def plan_lines(A):
    """Per tool: what the last 30 days of use would cost at list prices, set against what a plan costs.
    plan is the person's own if they said it; otherwise the listed plans are used as a yardstick."""
    q = A.get('last_30_days') or {}; bt = q.get('by_tool') or {}; known = A.get('plan_usd') or {}; out = []
    unp = {'claude' if re.search(r'claude|opus|sonnet|haiku|fable|mythos', str(m), re.I) else 'codex' for m in (A.get('unpriced_tokens') or {})}
    for k, nm in (('claude', 'Claude Code'), ('codex', 'Codex')):
        v = bt.get(k)
        if v is None: continue
        ref = sorted({x['usd'] for x in PLANS.get(k) or [] if isinstance(x, dict) and isinstance(x.get('usd'), (int, float)) and x['usd'] > 0})
        plan = known.get(k)
        if not plan and not ref: continue
        if plan:
            x = v / plan; times = nf(round(x, 1)) if x < 10 else nf(round(x))
            ph = L(f'{money(v)}, {times} times the price of the {money(plan)} plan', f'{money(v)}, {times} puta cijena plana od {money(plan)}'); low = v < plan
        else:
            lo = max([r for r in ref if r <= v], default=None); hi = min([r for r in ref if r > v], default=None); low = lo is None
            ph = (L(f'{money(v)}, less than the cheapest plan costs ({money(hi)} a month)', f'{money(v)}, manje od cijene najjeftinijeg plana ({money(hi)} mjesečno)') if lo is None else
                  L(f'{money(v)}, more than the largest plan costs ({money(lo)} a month)', f'{money(v)}, više od cijene najvećeg plana ({money(lo)} mjesečno)') if hi is None else
                  L(f'{money(v)}, between the plans at {money(lo)} and {money(hi)} a month', f'{money(v)}, između planova od {money(lo)} i {money(hi)} mjesečno'))
        if k in unp: low = False; ph += L(' (part of the use is on models with no known price and is not counted)', ' (dio korištenja je na modelima bez poznate cijene i nije ubrojen)')
        out.append(dict(tool=k, name=nm, value=v, plan=plan, low=low, phrase=ph, unpriced=k in unp))
    return out, q.get('limit_hits') or 0

def plan_block(A):
    lines, hits = plan_lines(A)
    if not lines: return ''
    h = f"<h3>{L('Are you using what you pay for', 'Koristite li ono što plaćate')}</h3><p class='note'>" + L('Your use in the last 30 days, at list prices, against what a monthly plan costs.', 'Vaše korištenje u zadnjih 30 dana, po cjeniku, u odnosu na cijenu mjesečnog plana.') + '</p>'
    h += viz.bars([(x['name'], x['value']) for x in lines], money) + '<ul>' + ''.join(f"<li>{E(x['name'])}: {E(x['phrase'])}.</li>" for x in lines) + '</ul>'
    say = []
    for x in lines:
        if x['low']: say.append(L(f"{x['name']}: at list prices this use would cost less than the plan. If next month looks the same, a smaller plan is enough.", f"{x['name']}: po cjeniku bi ovo korištenje stajalo manje od plana. Ako idući mjesec bude isto, dovoljan je manji plan."))
    if any(not x['low'] and not x['unpriced'] for x in lines): say.append(L('The plan pays off: the same use at list prices would cost more than it does.', 'Plan se isplati: isto bi korištenje po cjeniku stajalo više od njega.'))
    if hits >= 3: say.append(L(f"You hit a usage limit {hits} times in these 30 days. Change the habits above first (very long sessions, helper agents); if the limits keep coming, a larger plan makes sense.", f"U ovih 30 dana na ograničenje ste naišli {hits} puta. Prvo promijenite navike navedene iznad (vrlo duge sesije, pomoćni agenti); ako ograničenja i dalje dolaze, veći plan ima smisla."))
    if not A.get('plan_usd'): say.append(L('Which plan you have is not in the logs. Tell the assistant what you pay a month and the comparison will use your own plan.', 'U zapisima ne piše koji plan imate. Recite asistentu koliko plaćate mjesečno pa će usporedba koristiti vaš plan.'))
    return viz.fig(h + ''.join(f"<p>{E(x)}</p>" for x in say), 'plan')


# ---------- html ----------
E = viz.E
def page(title, body): return viz.page(title, body, LANG)
OUT_CLS = {'finished': 'o1', 'mostly finished': 'o2', 'partly': 'o3', 'abandoned': 'o4', 'unclear': 'o5'}
MONTHS = dict(hr=['sij', 'velj', 'ožu', 'tra', 'svi', 'lip', 'srp', 'kol', 'ruj', 'lis', 'stu', 'pro'], en=['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'])
def month(d): return MONTHS[LANG][int(d[5:7]) - 1]
def bars(rows, fmt=None): return viz.bars(rows, fmt or nf)
def tiles(items): return "<div class='score'>" + ''.join(viz.metric(v, k) for v, k in items) + '</div>'
def copy_block(lines): return "<div><button class='copy' onclick='cp(this)'>" + L('Copy', 'Kopiraj') + "</button><pre>" + E('\n'.join('- ' + x for x in lines)) + '</pre></div>'
def outcome_dots(oc, total=None):
    if sum(oc.get(k, 0) for k in OUTCOMES) > 60: return viz.stack([(tl(k), oc.get(k, 0), OUT_CLS[k]) for k in OUTCOMES], nf, thin=True, legend=False)
    return viz.dots([(OUT_CLS[k], oc.get(k, 0)) for k in OUTCOMES], total)
def outcome_legend(oc): return viz.legend([(f"{tl(k)} {oc[k]}", OUT_CLS[k]) for k in OUTCOMES if oc.get(k)])

def card(i, a, rule=False):
    h = f"<div class='card'><h3>{f'<span class=num>{i}</span>' if i else ''}{E(a['title'])}</h3><p>{E(a['why'])}</p><p class='do'>{E(a['do'])}</p>"
    if rule and a.get('rule'): h += f"<pre>{E(a['rule'])}</pre>"
    if a.get('check'): h += "<p class='chk'>" + L('How you will know it worked: ', 'Kako ćete znati da je pomoglo: ') + E(a['check']) + '</p>'
    return h + '</div>'

def kinds_table(wm):
    """Where the assistant works well and where it needs the most correcting, by kind of work. wm: kind -> counts."""
    rows = [(k, v) for k, v in sorted(wm.items(), key=lambda x: -(x[1].get('sessions') or 0)) if (v.get('sessions') or 0) >= 2]
    if len(rows) < 2: return ''
    c100 = lambda v: round(100 * (v.get('corrections') or 0) / v['prompts'], 1) if v.get('prompts') else None
    mx = max((c100(v) or 0 for _, v in rows), default=0) or 1; mc = max((v.get('cost') or 0 for _, v in rows), default=0) or 1
    def row(k, v):
        done = v.get('done', v.get('finished', 0)); c = c100(v)
        return (f"<tr><td class='name'>{E(tl(k))}</td><td>{viz.dots([('o1', done), ('o5', v['sessions'] - done)]) or of(done, v['sessions'])}</td>" +
                f"<td>{viz.ibar(c, mx, nf(c), 'user') if c is not None else ''}</td><td>{viz.ibar(v.get('cost') or 0, mc, money(v.get('cost') or 0))}</td></tr>")
    return (f"<div class='wrap'><table><tr><th>{L('Kind of work', 'Vrsta posla')}</th><th>{L('Sessions read: finished or mostly / not', 'Pročitane sesije: dovršeno ili uglavnom / nije')}</th><th>{L('Corrections per 100 prompts', 'Ispravaka na 100 poruka')}</th><th>{L('Est. value', 'Procj. vrijednost')}</th></tr>" +
            ''.join(row(k, v) for k, v in rows) + "</table></div><p class='note'>" + L('Few sessions per row: read it as a hint where to look, not as a measurement.', 'Malo je sesija po retku: čitajte kao naznaku gdje pogledati, a ne kao mjerenje.') + '</p>')

def unpriced_note(A):
    u = A.get('unpriced_tokens')
    if not u: return ''
    names = ', '.join(f"{m} ({nf(round(n / 1e6, 1))} M)" for m, n in list(u.items())[:6])
    return L(f"No price is known for: {names} (millions of tokens). Their use is counted in tokens and is not in the dollar figures.",
             f"Za ove modele cijena nije poznata: {names} (milijuni tokena). Njihovo korištenje brojeno je u tokenima i nije u iznosima u dolarima.")

def method(A):
    r = A.get('reading')
    en = ["Everything is read from the §AI§ logs on this computer. Chat on the web, other computers and other tools are not included.",
          "Dollar figures are an estimate of what the same use would cost at list prices. On a subscription they show how much you used, not what you paid." + (" Claude prices were taken from the cost Claude Code itself writes into its logs." if A['prices']['from_own_logs'] else ''),
          "Cost of long history = what it cost to re-read history beyond 150 thousand tokens on each message. It shows where use piles up; it is not a promise of savings, because a fresh session has its own cost.",
          "A very long session = more than 300 thousand tokens of context, or more than 70% of the model's limit where the log gives it.",
          "Outcomes, corrections and the other reading-based findings come from a model that read a shortened transcript of each session once: messages cut, tool output removed. They are that reader's judgement, not independently checked.",
          "Sessions with the same history (forks) are counted once."]
    hr = ["Sve je pročitano iz zapisa alata §AI§ na ovom računalu. Chat na webu, druga računala i drugi alati nisu uključeni.",
          "Iznosi u dolarima procjena su koliko bi isto korištenje stajalo po cjeniku. Uz pretplatu pokazuju koliko ste koristili, a ne koliko ste platili." + (" Cijene za Claude uzete su iz troška koji Claude Code sam upisuje u svoje zapise." if A['prices']['from_own_logs'] else ''),
          "Trošak duge povijesti = koliko je stajalo ponovno čitanje povijesti iznad 150 tisuća tokena kod svake poruke. Pokazuje gdje se korištenje gomila; ne obećava uštedu, jer i nova sesija ima svoju cijenu.",
          "Vrlo duga sesija = više od 300 tisuća tokena konteksta ili više od 70 % ograničenja modela, gdje ga zapis navodi.",
          "Ishodi, ispravci i ostali nalazi iz čitanja dolaze od modela koji je jednom pročitao skraćeni prijepis svake sesije: poruke su skraćene, a ispisi alata izostavljeni. To je procjena tog čitača i nije neovisno provjerena.",
          "Sesije s istom poviješću (grananja) brojene su jednom."]
    return f"<h2>{L('How these numbers are made', 'Kako su brojke nastale')}</h2><ul class='note'>" + ''.join(f'<li>{E(L(a, b))}</li>' for a, b in zip(en, hr)) + '</ul>'

# ---------- the synthesis step: what the sessions read have in common ----------
def digest_key(R): return hashlib.md5((str(RUBRIC) + LANG + ''.join(sorted(s['id'] for s, _ in R))).encode()).hexdigest()[:12]

def short_ids(R):
    n = 8
    while len({s['id'][:n] for s, _ in R}) < len(R) and n < 40: n += 4
    return n, {s['id'][:n]: s for s, _ in R}

def write_digest(path, A, R):
    """Everything the readers found, one small record per session, for the assistant that writes insights.json. Private."""
    n, _ = short_ids(R)
    D = dict(key=digest_key(R), language=LANG, sessions_read=len(R),
             measured_by_the_script=[f"{a['title']}: {a['why']}" for a in advice(A)], works=working(A),
             sessions=[dict(id=s['id'][:n], title=s['title'][:70], started=s['start'].date().isoformat(), tool=s['src'], est_value=round(s['cost']), prompts=s['np'],
                            kind=v['kind'], outcome=v['outcome'], result_checked=v['checked'], corrections=v['corrections'], correction_types=v['correction_types'],
                            rework_loops=v['rework'], topics=v['topics'], should_have_split=v['split'], first_brief_score=v['brief'], brief_gap_caused_rework=v['brief_gap'],
                            waste_cause=v['waste'], repeated_instructions=v['repeated'], advice=v['advice'], fix_for_assistant=v['fix'])
                       for s, v in sorted(R, key=lambda x: -x[0]['cost'])])
    json.dump(D, open(path, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)

def load_insights(path, R):
    """insights.json in the shape the report prints, or the reason it cannot be used. A pattern counts only with
    sessions that were really read, and the report prints that count itself, so the writer cannot inflate it."""
    try: raw = json.load(open(path, encoding='utf-8'))
    except FileNotFoundError: return None, 'not written yet'
    except Exception: return None, 'insights.json is not valid JSON'
    if not isinstance(raw, dict) or raw.get('based_on') != digest_key(R): return None, 'insights.json was written for a different set of sessions'
    n, ids = short_ids(R); need = 2 if len(R) >= 6 else 1
    def sess(x):
        out = []
        for i in (x if isinstance(x, list) else []):
            m = [s for s, _ in R if len(str(i)) >= 6 and s['id'].startswith(str(i))]      # a shortened id is fine while it points at one session
            if len(m) == 1 and m[0] not in out: out.append(m[0])
        return out
    txt = lambda x, cap: ' '.join(x.split())[:cap] if isinstance(x, str) else ''
    lst = lambda k: [x for x in (raw.get(k) if isinstance(raw.get(k), list) else []) if isinstance(x, dict)]
    I = dict(summary=txt(raw.get('summary'), 600), patterns=[], rules=[], strengths=[]); dropped = 0
    for x in lst('patterns')[:5]:
        d = dict(title=txt(x.get('title'), 120), what=txt(x.get('what'), 600), do=txt(x.get('do'), 600), check=txt(x.get('check'), 240), sessions=sess(x.get('sessions')))
        if d['title'] and d['what'] and d['do'] and len(d['sessions']) >= need: I['patterns'].append(d)
        else: dropped += 1
    for x in lst('rules')[:8]:
        d = dict(rule=txt(x.get('rule'), 240), sessions=sess(x.get('sessions')))
        if d['rule'] and len(d['sessions']) >= need: I['rules'].append(d)
        else: dropped += 1
    for x in lst('strengths')[:3]:
        d = dict(text=txt(x.get('text'), 300), sessions=sess(x.get('sessions')))
        if d['text'] and len(d['sessions']) >= need: I['strengths'].append(d)
        else: dropped += 1
    I['dropped'] = dropped
    if not I['patterns']: return None, f'insights.json has no pattern backed by at least {need} sessions read'
    return I, None

def seen_in(ss, n, examples=True):
    t = L(f"Seen in {of(len(ss), n)} sessions read.", f"Vidi se u {of(len(ss), n)} pročitanih sesija.")
    if examples:
        ex = '; '.join(f"{s['title'][:60]} ({date(s['start'].date().isoformat())})" for s in sorted(ss, key=lambda s: -s['cost'])[:3])
        t += L(' For example: ', ' Na primjer: ') + ex + '.'
    return t


def do_box(text): return f"<p class='do'><b>{L('Do this', 'Što napraviti')}</b>{E(text)}</p>"

def lever_amount(A, key):
    if key == 'helpers': return money(A['helper_smaller_model_scenario']), L('less in the smaller-model scenario', 'manje u scenariju s manjim modelom')
    if key == 'cold': return money(A['cold_restart_cost']), L('re-loading history after breaks', 'ponovno učitavanje povijesti nakon pauza')
    if key == 'limits': return f"{A['limit_hits']['total']}×", L('a usage limit was hit', 'nailazak na ograničenje')
    if key == 'tools': return pc(A['tool_error_rate']), L('of tool calls failed', 'poziva alata palo je')
    if key == 'split': return pc(A['prompts_long_share']), L('of prompts in very long sessions', 'poruka u vrlo dugim sesijama')
    return '', ''

def score_cards(A):
    """The five numbers to take in first. Colour says only what the thresholds in signals() already say."""
    r = A['reading']; sig = signals(A); m = []
    good, warn = L('going well', 'ide dobro'), L('room to improve', 'ima prostora')
    if r:
        n = r['sessions_read']; done = r['outcome'].get('finished', 0) + r['outcome'].get('mostly finished', 0)
        st = 'good' if n >= 5 and done >= 0.85 * n else ''
        m.append(viz.metric(nf(done), L('sessions read ended finished or mostly finished', 'pročitanih sesija završilo je dovršeno ili uglavnom dovršeno'), st, good if st else '', outcome_dots(r['outcome']), L(f'of {n}', f'od {n}')))
        a, u = r['corrections_assistant_side'], r['corrections_user_side']
        m.append(viz.metric(nf(r['corrections_per_100']), L('times you corrected the assistant per 100 prompts', 'puta ste ispravili asistenta na 100 poruka'), '', '',
                            viz.stack([(L("assistant's miss", 'propust asistenta'), a, 's1'), (L('you changed your mind', 'promijenili ste što želite'), u, 's2')], nf, thin=True) if a + u else ''))
    st = 'warn' if 'split' in sig else ('good' if A['prompts_long_share'] < 10 else '')
    m.append(viz.metric(pc(A['prompts_long_share']), L('of your prompts were typed into a very long session', 'vaših poruka upisano je u vrlo dugu sesiju'), st, warn if st == 'warn' else (good if st else ''),
                        viz.stack([(L('in very long sessions', 'u vrlo dugim sesijama'), A['prompts_long_share'], 's2'), (L('elsewhere', 'drugdje'), 100 - A['prompts_long_share'], 'o5')], pc, thin=True, legend=False)))
    m.append(viz.metric(pc(A['top10_share']), L('of use went into your 10 largest sessions', 'korištenja otišlo je na 10 najvećih sesija'), '', '',
                        viz.stack([(L('10 largest sessions', '10 najvećih sesija'), A['top10_share'], 's1'), (L('all the others', 'sve ostale'), 100 - A['top10_share'], 'o5')], pc, thin=True, legend=False)))
    Lh = A['limit_hits']
    st = 'warn' if 'limits' in sig else ('good' if not Lh['total'] else '')
    m.append(viz.metric(nf(Lh['total']), L(f"times you hit a usage limit, on {Lh['days']} days", f"puta ste naišli na ograničenje, u {Lh['days']} {dana(Lh['days'])}") if Lh['total'] else L('usage limits hit', 'nailazaka na ograničenje'), st, warn if st == 'warn' else (good if st else '')))
    return "<div class='score'>" + ''.join(m) + '</div>'

def session_map(A, R, S):
    """Every session as a rectangle sized by its estimated value: shows at a glance how few sessions carry the use."""
    V = {s['id']: v for s, v in R}; H = sorted([s for s in S if not s['sched'] and s['cost'] > 0], key=lambda s: -s['cost'])
    if len(H) < 4: return ''
    top = H[:24]; rest = H[24:]; items = []
    for s in top:
        v = V.get(s['id']); fill = '--' + OUT_CLS[v['outcome']] if v else '--off'
        tip = f"{s['title'][:80]} · {money(s['cost'])} · {s['np']} {L('prompts', 'poruka')} · {date(s['start'].date().isoformat())} · {tl(v['outcome']) if v else tl('not read')}"
        items.append((s['title'], s['cost'], money(s['cost']), fill, tip))
    if rest:
        rc = sum(s['cost'] for s in rest); lab = L(f'the other {nf(len(rest))} sessions', f'ostalih {nf(len(rest))} sesija')
        items.append((lab, rc, money(rc), '--off', f'{lab} · {money(rc)}'))
    used = [k for k in OUTCOMES if any(V.get(s['id'], {}).get('outcome') == k for s in top)]
    return (viz.treemap(items) + viz.legend([(tl(k), OUT_CLS[k]) for k in used] + [(L('not read', 'nije pročitano'), 'o5" style="background:var(--off)')]) +
            "<p class='note'>" + L('Each rectangle is one session; its area is its estimated value. Hover for details.', 'Svaki pravokutnik je jedna sesija, a površina je njezina procijenjena vrijednost. Detalji se vide kad pokazivač stane na pravokutnik.') + '</p>')


def report(A, R, S, steps=(), I=None):
    r = A['reading']; adv = advice(A); ok = working(A); top = next_week(adv)
    title = L('How you use §AI§', 'Kako koristite §AI§')
    b = [f"<h1>{title}</h1><p class='sub'>{E(A['name']) + ' · ' if A.get('name') else ''}{date(A['first'])} {L('to', 'do')} {date(A['last'])} · {L('sessions', 'sesija')}: {nf(A['sessions'])} · {L('your prompts', 'vaših poruka')}: {nf(A['prompts'])} · {L('estimated value of use', 'procijenjena vrijednost korištenja')}: {money(A['cost'])}</p>",
         "<p class='priv'>" + L("Private report: it contains session titles and advice drawn from your conversations. The file meant for a team lead is <b>" + SHARE + "</b>.",
                                "Privatni izvještaj: sadrži naslove sesija i savjete izvedene iz vaših razgovora. Voditelju tima namijenjena je datoteka <b>" + SHARE + "</b>.") + "</p>"]
    # ----- at a glance
    if I and I['summary']: b.append(f"<p class='lead'>{E(I['summary'])}</p>")
    b.append(viz.fig(score_cards(A) + (outcome_legend(r['outcome']) if r else ''), 'overview', False) + f"<p class='note'>{E(coverage(A))} " +
             L('Dollar figures estimate what the same use would cost at list prices; on a subscription they show how much you used, not a bill.', 'Iznosi u dolarima procjena su koliko bi isto korištenje stajalo po cjeniku; uz pretplatu pokazuju koliko ste koristili, a ne račun.') + '</p>')
    # ----- what to change
    setup = [a for a in adv if a['group'] == 'setup']; asst = [a for a in adv if a['group'] == 'assistant']
    if I:
        n = r['sessions_read']
        b.append(f"<h2>{L('What to change', 'Što promijeniti')}</h2><p class='h2sub'>{L('Patterns that repeat across your own sessions, most important first.', 'Obrasci koji se ponavljaju u vašim sesijama, najvažniji prvi.')}</p>")
        for i, p in enumerate(I['patterns'], 1):
            k = len(p['sessions']); ex = '; '.join(s['title'][:48] for s in sorted(p['sessions'], key=lambda s: -s['cost'])[:3])
            b.append(f"<div class='card pat'><div class='ev'><div class='n'>{k}<small> {L('of', 'od')} {n}</small></div>{viz.dots([('on', k)], n)}<div class='cap'>{L('sessions read', 'pročitanih sesija')}</div></div>" +
                     f"<div><h3><span class='num'>{i}</span>{E(p['title'])}</h3><p>{E(p['what'])}</p>{do_box(p['do'])}" +
                     ("<p class='chk'>" + L('How you will know it worked: ', 'Kako ćete znati da je pomoglo: ') + E(p['check']) + '</p>' if p['check'] else '') +
                     f"<p class='chk'>{L('For example', 'Na primjer')}: {E(ex)}.</p></div></div>")
    else:
        b.append(f"<h2>{L('Three things to try next week', 'Tri stvari za idući tjedan')}</h2>")
        for i, a in enumerate(top, 1):
            b.append(f"<div class='card'><h3><span class='num'>{i}</span>{E(a['title'])}</h3><p>{E(a['why'])}</p>{do_box(a['do'])}" + (f"<pre>{E(a['rule'])}</pre>" if a.get('rule') else '') +
                     ("<p class='chk'>" + L('How you will know it worked: ', 'Kako ćete znati da je pomoglo: ') + E(a['check']) + '</p>' if a.get('check') else '') + '</div>')
        if not top: b.append(f"<p>{L('The evidence does not support a recommendation yet.', 'Iz dostupnih podataka zasad ne proizlazi nijedna preporuka.')}</p>")
        setup = [a for a in setup if a not in top]
    mb = monthly_block(A)
    b.append(mb + (trend_block(A) if A['trend'].get('since') or not mb else ''))        # before/after only once there is an earlier report to compare with
    # ----- where the use goes
    b.append(viz.fig(f"<h2>{L('Where the use goes', 'Na što odlazi korištenje')}</h2><p class='h2sub'>" +
             L(f"{money(A['cost'])} at list prices across {nf(A['sessions'])} sessions. {pc(A['top10_share'])} of it sits in the 10 largest.", f"{money(A['cost'])} po cjeniku kroz {nf(A['sessions'])} sesija. Od toga je {pc(A['top10_share'])} u 10 najvećih.") + '</p>' + session_map(A, R, S), 'sessions'))
    wk = A['weekly']
    if len(wk) >= 4:
        b.append(viz.fig(f"<h3>{L('Week by week', 'Tjedan po tjedan')}</h3>" + viz.weekbars([(w['week'], w['cost']) for w in wk], money, A['limit_weeks'], L('limit hits', 'nailazaka na ograničenje'), month) +
                 ("<p class='note'>" + L('Red dots: weeks in which you hit a usage limit, with how many times.', 'Crvene točke: tjedni u kojima ste naišli na ograničenje, s brojem nailazaka.') + '</p>' if A['limit_weeks'] else ''), 'weeks') + limit_calendar(A))
    big = sum(A['cost_by_context'][k] for k in CTXB[3:]); cls = ['', '', '', 'user', 'user']
    left = (f"<h3>{L('The fuller the session, the more each message costs', 'Što je sesija punija, to svaka poruka više košta')}</h3>" + viz.bars([(k, A['cost_by_context'][k], c) for k, c in zip(CTXB, cls)], money) +
            "<p class='note'>" + L(f"Use by how much history the session already held (tokens). {pc(round(100 * big / max(1, A['cost'])))} was spent above 300 thousand.", f"Korištenje prema tome koliko je povijesti sesija već imala (tokeni). Iznad 300 tisuća potrošeno je {pc(round(100 * big / max(1, A['cost'])))}.") + '</p>')
    mc = list(A['model_cost'].items()); mparts = [(k, v, f's{i + 1}') for i, (k, v) in enumerate(mc[:7])] + ([(L('other', 'ostalo'), sum(v for _, v in mc[7:]), 's9')] if len(mc) > 7 else [])
    right = f"<h3>{L('By model', 'Po modelu')}</h3>" + viz.stack(mparts, money)
    if A['helper_cost']:
        right += f"<h3>{L('Main conversation and helper agents', 'Glavni razgovor i pomoćni agenti')}</h3>" + viz.stack([(L('main conversation', 'glavni razgovor'), A['cost'] - A['helper_cost'], 's1'), (L('helper agents', 'pomoćni agenti'), A['helper_cost'], 's2')], money)
    b.append(f"<div class='two'><div>{viz.fig(left, 'context')}</div><div>{viz.fig(right, 'models')}</div></div>" + plan_block(A))
    if unpriced_note(A): b.append(f"<p class='note'>{E(unpriced_note(A))}</p>")
    if setup:
        b.append(f"<h3>{L('What to do about it', 'Što s tim')}</h3>")
        for a in setup:
            amt, cap = lever_amount(A, a['key'])
            b.append(f"<div class='card lev'><div><h3>{E(a['title'])}</h3><p>{E(a['why'])}</p>{do_box(a['do'])}</div><div class='amt'>{E(amt)}<small>{E(cap)}</small></div></div>")
    # ----- rules worth saving, in one block to copy
    rules = [x['rule'] for x in (I['rules'] if I else [])] or [a['rule'] for a in asst if a.get('rule')]
    if rules:
        b.append(f"<h2>{L('Rules to save, so you stop repeating them', 'Pravila za spremanje, da ih više ne ponavljate')}</h2><p class='h2sub'>" +
                 L('Copy the ones that always hold for you and tell the assistant: "remember these rules". They then apply in every new session.', 'Kopirajte ona koja za vas uvijek vrijede i recite asistentu: „zapamti ova pravila”. Nakon toga vrijede u svakoj novoj sesiji.') + "</p>" + copy_block(rules))
        if I and I['rules']: b.append("<p class='note'>" + L('Each comes from something you had to repeat or correct in two or more of the sessions read.', 'Svako dolazi iz nečega što ste morali ponoviti ili ispraviti u dvije ili više pročitanih sesija.') + '</p>')
    # ----- what works
    strengths = [x['text'] for x in (I['strengths'] if I else [])]
    if ok or strengths: b.append(f"<h2>{L('What works, keep doing it', 'Što vam ide dobro i vrijedi zadržati')}</h2><ul class='ok'>" + ''.join(f'<li>{E(x)}</li>' for x in strengths + ok) + '</ul>')
    # ----- the assistant's side
    if r and (asst or r['corrections']):
        b.append(f"<h2>{L('Where the assistant gets it wrong', 'Gdje asistent griješi')}</h2>")
        if r['corrections']:
            lab = dict(CORR)
            b.append("<p class='h2sub'>" + L(f"In the sessions read you corrected the assistant {nf(r['corrections'])} times. Correcting is part of working carefully; what matters is which corrections keep coming back.",
                                              f"U pročitanim sesijama ispravili ste asistenta {nf(r['corrections'])} puta. Ispravljanje je dio pažljivog rada; važno je koji se ispravci stalno vraćaju.") + "</p>" +
                     viz.fig(viz.bars([(tl(lab[k]), v, 'user' if k in USER_SIDE else ('mut' if k == 'other' else '')) for k, v in sorted(r['corrections_by_cause'].items(), key=lambda x: -x[1])], nf), 'corrections', False) +
                     "<p class='note'>" + L('Two readers of the same session agree on roughly how many corrections there were, less often on their cause. Read this as the rough order, not as exact counts.', 'Dva čitača iste sesije slažu se otprilike oko broja ispravaka, a rjeđe oko uzroka. Čitajte ovo kao približan poredak, a ne kao točne brojke.') + '</p>')
        if A['interrupts']: b.append("<p class='note'>" + L(f"You stopped the assistant mid-answer {nf(A['interrupts'])} times ({nf(A['stops_per_100'])} per 100 prompts). This counts pressing stop and refusing an action it wanted to take.", f"Asistenta ste usred odgovora zaustavili {nf(A['interrupts'])} puta ({nf(A['stops_per_100'])} na 100 poruka). Broji se i prekid odgovora i odbijanje radnje koju je htio napraviti.") + '</p>')
        if asst: b.append(f"<h3>{L('The main thing it should have done differently, by session', 'Glavna stvar koju je trebao napraviti drugačije, po sesiji')}</h3>" +
                          viz.bars([(a['title'], signals(A)[a['key']]['a']) for a in asst], lambda v: of(v, r['sessions_read'])))
    if r and kinds_table(r['work_mix']):
        b.append(viz.fig(f"<h2>{L('Where it goes well and where it does not', 'Gdje ide dobro, a gdje ne')}</h2><p class='h2sub'>{L('By kind of work, in the sessions read.', 'Po vrsti posla, u pročitanim sesijama.')}</p>" + kinds_table(r['work_mix']), 'kinds'))
    # ----- the rest, folded
    d = []
    if r:
        if r['sample']['random'] >= 5: d.append("<p class='note'>" + L(f"Among the {nf(r['sample']['random'])} sessions picked at random: ", f"Među {nf(r['sample']['random'])} nasumično odabranih sesija: ") + ', '.join(f"{tl(k)} {v}" for k, v in r['outcome_random'].items()) + '.</p>')
        if not I:
            rep = collections.Counter()
            for _, v in R:
                for x in v['repeated']: rep[x.rstrip('.')] += 1
            if rep:
                d.append(f"<h3>{L('Instructions you repeated: candidates for a saved rule', 'Upute koje ste ponavljali: kandidati za spremljeno pravilo')}</h3><p class='note'>" +
                         L('Taken from single sessions, so some are one-off. Keep only what always holds for you.', 'Uzete su iz pojedinih sesija, pa su neke jednokratne. Zadržite samo ono što za vas uvijek vrijedi.') + "</p>" + copy_block([k[0].upper() + k[1:] for k, _ in rep.most_common(12) if k]))
    d.append(tiles([(money(A['long_history_cost']), L(f"cost of long history ({pc(A['long_history_share'])} of use)", f"trošak duge povijesti ({pc(A['long_history_share'])} korištenja)")),
                    (money(A['helper_cost']), L(f"helper agents ({pc(A['helper_share'])} of use)", f"pomoćni agenti ({pc(A['helper_share'])} korištenja)")),
                    (money(A['cold_restart_cost']), L(f"re-loading history after a break ({nf(A['cold_restarts'])} times)", f"ponovno učitavanje povijesti nakon pauze ({nf(A['cold_restarts'])} puta)"))]))
    Lh = A['limit_hits']
    if Lh['total']:
        d.append(f"<h3>{L('Limits you ran into', 'Ograničenja na koja ste naišli')}: " + L(f"{Lh['total']} times on {Lh['days']} days", f"{Lh['total']} puta u {Lh['days']} {dana(Lh['days'])}") + "</h3>" +
                 bars([(tl(k), v) for k, v in sorted(Lh['by_kind'].items(), key=lambda x: -x[1])]))
    if len(A['by_tool']) > 1:
        d.append(f"<h3>{L('By tool', 'Po alatu')}</h3>" + bars([(dict(claude='Claude Code', codex='Codex')[k], v['cost']) for k, v in A['by_tool'].items()], money) +
                 "<p class='note'>" + L('The two tools record use differently, so this is not a comparison of which is more efficient.', 'Dva alata različito bilježe korištenje, pa ovo nije usporedba koji je učinkovitiji.') + "</p>")
    if len(A['effort_cost']) > 1: d.append(f"<h3>{L('Codex: by reasoning effort', 'Codex: po razini razmišljanja')}</h3>" + bars(list(A['effort_cost'].items()), money))
    if A['helper_cost']: d.append("<h3>" + L('Helper agents by model', 'Pomoćni agenti po modelu') + "</h3>" + bars(list(A['helper_model_cost'].items()), money))
    if A['review_cost']: d.append("<p class='note'>" + L(f"Codex's automatic safety reviews of its own actions: about {money(A['review_cost'])}.", f"Automatske sigurnosne provjere kojima Codex pregledava vlastite radnje: oko {money(A['review_cost'])}.") + "</p>")
    b.append(f"<h2>{L('More numbers', 'Još brojki')}</h2><details><summary>{L('Limits, tools, helper agents', 'Ograničenja, alati, pomoćni agenti')}</summary>" + ''.join(d) + '</details>')
    V = {s['id']: v for s, v in R}
    rows = []
    for s in sorted([s for s in S if not s['sched']], key=lambda s: -s['cost'])[:20]:
        v = V.get(s['id']); a = (v['advice'][0] if v and v['advice'] else ('' if v else L('not read', 'nije pročitano')))
        res = (f"<i class='sw {OUT_CLS[v['outcome']]}'></i>" if v else '') + E(tl(v['outcome'] if v else 'not read')) + (f" <span class='pill'>{L('mixed topics', 'miješane teme')}</span>" if v and v['split'] else '')
        rows.append(f"<tr><td>{E(s['title'][:70])}</td><td>{s['start'].date().isoformat()}</td><td class='r'>{money(s['cost'])}</td><td class='r'>{s['np']}</td><td>{res}</td><td>{E(a)}</td></tr>")
    b.append(f"<details><summary>{L('Your 20 largest sessions, with what to do differently in each', 'Vaših 20 najvećih sesija i što u svakoj idući put drugačije')}</summary><div class='wrap'><table><tr><th>{L('Session', 'Sesija')}</th><th>{L('Started', 'Početak')}</th><th class='r'>{L('Est. value', 'Procj. vrijednost')}</th><th class='r'>{L('Prompts', 'Poruka')}</th><th>{L('Result', 'Ishod')}</th><th>{L('What to do differently', 'Što idući put drugačije')}</th></tr>" + ''.join(rows) + '</table></div></details>')
    if steps: b.append(f"<h2>{L('Working in a team?', 'Radite u timu?')}</h2><ul>" + ''.join(f'<li>{E(x)}</li>' for x in steps) + "</ul>")
    b.append(method(A))
    return page(title, ''.join(b))


# ---------- the file that leaves the computer ----------
MODEL_KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9.\-_ ]{0,39}')

def shareable(A):
    """Built field by field: counts, shares, dollar estimates and names from fixed lists. Nothing is copied wholesale,
    so text a reader wrote can not end up here. Hours worked are left out and personal use is folded into 'other'."""
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) else None
    def nums(d, keys=None):
        return {k: v for k, v in (d or {}).items() if num(v) is not None and (k in keys if keys is not None else bool(MODEL_KEY.fullmatch(str(k))))}
    day = lambda x: x if isinstance(x, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', x) else None
    B = dict(tool=A['tool'] if A['tool'] in ('claude-code', 'codex', 'both') else None, version=VERSION, generated=A['generated'],
             id=A.get('id'), name=A.get('name'), first=day(A['first']), last=day(A['last']))
    for k in ('sessions', 'automated_runs', 'prompts', 'model_calls', 'cost', 'long_history_cost', 'long_history_share', 'cold_restart_cost', 'cold_restarts',
              'compactions', 'interrupts', 'stops_per_100', 'tool_results', 'tool_error_rate', 'prompts_long_share', 'top10_share', 'helper_cost', 'helper_share',
              'helper_smaller_model_scenario', 'review_cost'): B[k] = num(A.get(k))
    B['by_tool'] = {k: nums(v, ('sessions', 'prompts', 'cost', 'read')) for k, v in A['by_tool'].items() if k in ('claude', 'codex')}
    B['unpriced_tokens'] = nums(A['unpriced_tokens']); B['model_cost'] = nums(A['model_cost']); B['helper_model_cost'] = nums(A['helper_model_cost'])
    B['effort_cost'] = nums(A['effort_cost'])
    B['cost_by_context'] = nums(A['cost_by_context'], CTXB); B['prompts_by_context'] = nums(A['prompts_by_context'], CTXB)
    B['by_length'] = [dict(prompts=x['prompts'], sessions=x['sessions'], cost=x['cost']) for x in A['by_length'] if x['prompts'] in ('1-2', '3-20', '21-100', '101+')]
    Lh = A['limit_hits']
    B['limit_hits'] = dict(total=num(Lh['total']), days=num(Lh['days']), by_kind=nums(Lh['by_kind'], [k for k in TR if 'imit' in k or 'credits' in k]),
                           by_month={k: v for k, v in Lh['by_month'].items() if re.fullmatch(r'\d{4}-\d\d', k) and num(v) is not None})
    PK = ('cost', 'prompts', 'prompts_long_share', 'sessions', 'stops', 'stops_per_100', 'limit_hits', 'limit_days', 'sessions_read', 'corrections_per_100', 'done', 'split_sessions')
    per = lambda x: dict(nums(x, PK), by_tool=nums(x.get('by_tool'), ('claude', 'codex')))
    for k in ('last_30_days', 'previous_30_days'): B[k] = per(A[k])
    t = A['trend']; B['trend'] = dict(since=day(t['since']), days=num(t['days']), before=per(t['before']), after=per(t['after']))
    B['monthly'] = [dict(per(x), month=x['month'], partial=bool(x.get('partial'))) for x in A['monthly'] if re.fullmatch(r'\d{4}-\d\d', str(x.get('month')))][-24:]
    B['limit_days'] = {k: v for k, v in A['limit_days'].items() if day(k) and num(v) is not None}
    B['plan_usd'] = nums(A.get('plan_usd'), ('claude', 'codex'))
    B['weekly'] = [dict(week=x['week'], cost=x['cost'], prompts=x['prompts']) for x in A['weekly'] if day(x['week'])][-80:]
    B['limit_weeks'] = {k: v for k, v in A['limit_weeks'].items() if day(k) and num(v) is not None}
    r = A.get('reading'); B['reading'] = None
    if r:
        wm = {k: dict(v) for k, v in r['work_mix'].items() if k in KINDS}
        p = wm.pop('personal', None)
        if p:
            o = wm.setdefault('other', {})
            for k in p: o[k] = o.get(k, 0) + p[k]
        Q = {k: num(r[k]) for k in ('rubric', 'sessions_read', 'eligible', 'cost_covered_share', 'prompts_read', 'middle_omitted', 'low_confidence', 'corrections',
                                    'corrections_per_100', 'corrections_user_side', 'corrections_assistant_side', 'rework_loops', 'rework_sessions',
                                    'brief_gap_sessions', 'brief_judged', 'vague_prompts', 'split_sessions', 'repeated_sessions')}
        Q.update(sample=nums(r['sample'], ('costliest', 'random')), outcome=nums(r['outcome'], OUTCOMES), outcome_random=nums(r['outcome_random'], OUTCOMES),
                 corrections_by_cause=nums(r['corrections_by_cause'], dict(CORR)), checked=nums(r['checked'], CHECKED), accepted=nums(r['accepted'], ACCEPTED),
                 brief_scores=nums(r['brief_scores'], list('12345')), waste_cause=nums(r['waste_cause'], WASTE),
                 smaller_model_candidates=nums(r['smaller_model_candidates'], ('sessions', 'cost')),
                 work_mix={k: nums(v, ('sessions', 'cost', 'finished', 'done', 'corrections', 'prompts')) for k, v in wm.items()},
                 habit_themes=nums(r['habit_themes'], dict(HABITS)), assistant_fix_themes=nums(r['assistant_fix_themes'], dict(FIXES)))
        B['reading'] = Q
    return B


def share_code(out):
    """A random code, made once per output folder and kept there. It keeps files from different people apart and lets a newer
    file from the same person replace their older one in the team view. It says nothing about who they are."""
    f = os.path.join(out, 'code.txt')
    try:
        c = open(f).read().strip()
        if re.fullmatch(r'[a-z0-9]{5}', c): return c
    except Exception: pass
    import secrets
    c = ''.join(secrets.choice('abcdefghjkmnpqrstuvwxyz23456789') for _ in range(5))
    open(f, 'w').write(c); return c


def detect_name():
    """The person's name as this computer knows it; the login name if nothing better is found."""
    import getpass
    try:
        if sys.platform == 'darwin':
            import subprocess
            n = subprocess.run(['id', '-F'], capture_output=True, text=True, timeout=5).stdout.strip()
            if n: return n
        elif os.name == 'nt':
            import ctypes
            buf = ctypes.create_unicode_buffer(256); size = ctypes.c_ulong(256)
            if ctypes.windll.secur32.GetUserNameExW(3, buf, ctypes.byref(size)) and buf.value.strip(): return buf.value.strip()
        else:
            import pwd
            n = pwd.getpwuid(os.getuid()).pw_gecos.split(',')[0].strip()
            if n: return n
    except Exception: pass
    try: return getpass.getuser()
    except Exception: return ''


def slug(name):
    import unicodedata
    t = name.replace('đ', 'd').replace('Đ', 'D')
    t = unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', t).strip('-')


def share_identity(out, name_arg):
    """Whose name goes on the shared file: the one given, else the one remembered in DIR/share.txt, else the name this
    computer's account has. The file always carries a name; with none to be found, no shared file is written."""
    f = os.path.join(out, 'share.txt')
    choice = (name_arg or '').strip()
    if not choice:
        try: choice = open(f, encoding='utf-8').read().strip()
        except Exception: choice = ''
        if choice == 'anonymous': choice = ''              # a choice an older version allowed
        choice = choice or detect_name() or ''
    if not slug(choice): return None
    open(f, 'w', encoding='utf-8').write(choice)
    return choice[:80]


def next_steps(name):
    if not name:
        return [L('The file for the team view was not made, because this computer does not know your name. Tell me your first and last name and I will make it.',
                  'Datoteka za timski pregled nije napravljena jer ovo računalo ne zna vaše ime. Recite mi ime i prezime pa ću je napraviti.')]
    return [
        L(f'Reports can be merged into one team view. The file for that is {SHARE}. It holds your counts and the categories of the findings (for example how many sessions were finished, how many corrections of which kind): no session titles, no messages, no hours worked. It carries your name ({name}), and in the team view your numbers are shown under that name, next to those of your colleagues.',
          f'Izvještaji se mogu spojiti u jedan timski pregled. Za to služi datoteka {SHARE}. U njoj su vaše brojke i kategorije nalaza (na primjer koliko je sesija dovršeno i koliko je bilo kojih ispravaka): nema naslova sesija, poruka ni sati rada. Na njoj je vaše ime ({name}), a u timskom pregledu vaše su brojke prikazane pod tim imenom, uz brojke kolega.'),
        L('If you are a team member: send that one file to your team lead (mail, Slack or a shared folder). Do not send report.html; it is private.',
          'Ako ste član tima: tu jednu datoteku pošaljite voditelju tima (mail, Slack ili zajednička mapa). Datoteku report.html ne šaljite; ona je privatna.'),
        L('If you are the team lead: ask everyone to run the same analysis ("analyse how I use §AI§") and send you their file. Put the files in one folder, open that folder in the app and write "merge these summaries into a team view".',
          'Ako ste voditelj tima: zamolite sve da pokrenu istu analizu („analiziraj kako koristim §AI§”) i pošalju vam svoju datoteku. Stavite datoteke u jednu mapu, otvorite tu mapu u aplikaciji i napišite „spoji ove sažetke u timski pregled”.'),
        L('Is the name wrong? Tell me the right one and I will put it on the file.', 'Ime nije točno? Recite mi točno pa ću ga upisati u datoteku.'),
    ]


def main():
    global LANG, SHARE, AIMODE
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(os.getcwd(), 'work-better-with-ai'))
    ap.add_argument('--prepare', type=int, default=0, help='write shortened transcripts of N unread sessions: two thirds the costliest, one third at random')
    ap.add_argument('--days', type=int, default=0, help='only sessions started in the last N days')
    ap.add_argument('--name', default='', help='name to put on the shared file (default: the name this computer knows); the file always carries a name')
    ap.add_argument('--plan', default='', help='what the person pays a month, in US dollars, for example "claude=200,codex=20"; remembered for later runs')
    ap.add_argument('--source', default='auto', choices=['auto', 'claude', 'codex'], help='which logs to read (default: whatever is on this computer)')
    ap.add_argument('--lang', default='hr', choices=['hr', 'en'], help='language of the report (default Croatian)')
    a = ap.parse_args(); LANG = a.lang
    try: sys.stdout.reconfigure(encoding='utf-8')
    except Exception: pass
    out = os.path.abspath(os.path.expanduser(a.out)); vdir = os.path.join(out, 'verdicts'); mdir = os.path.join(out, 'meta'); work = os.path.join(out, 'work')
    os.makedirs(vdir, exist_ok=True); os.makedirs(mdir, exist_ok=True)
    jobs, zskip = logs.find_jobs(a.source)
    if not jobs and zskip: sys.exit(f'CANNOT_READ: the only logs here are {zskip} compressed Codex sessions, and this computer has neither Python 3.14+ nor the zstd program to open them.')
    if not jobs: sys.exit('NO_LOGS: no Claude Code logs (~/.claude/projects) and no Codex logs (~/.codex/sessions) on this computer.')
    jobs.sort(key=lambda j: -os.path.getsize(j[1]))
    with Pool(min(8, os.cpu_count() or 2)) as p:
        raw = list(p.imap_unordered(logs.scan_any, jobs, chunksize=1))
    unreadable = sum(r.get('unreadable', 0) for r in raw); raw = [r for r in raw if not r.get('empty')]
    here = os.path.dirname(os.path.abspath(__file__))
    P = logs.Pricer([os.path.join(out, 'prices.json'), os.path.join(here, '..', 'references', 'prices.json')], [x for r in raw for x in r['cost_rows']])
    raw = logs.codex_attach(raw)
    load_plans([os.path.join(out, 'prices.json'), os.path.join(here, '..', 'references', 'prices.json')])
    viz.PNG_FAIL = L(viz.PNG_FAIL, 'Ovaj preglednik nije uspio spremiti sliku. Napravite snimku zaslona.')
    S, limits = measure(raw, P)
    if a.days:
        cut = dt.datetime.now().astimezone() - dt.timedelta(days=a.days)
        S = [s for s in S if s['start'] >= cut]; limits = [l for l in limits if (ts(l[0]) or cut) >= cut]
    if not S: sys.exit('NO_LOGS: no sessions found' + (f' in the last {a.days} days.' if a.days else '.'))
    hs = {s['src'] for s in S if not s['sched']} or {s['src'] for s in S}
    AIMODE = 'both' if len(hs) > 1 else hs.pop()
    V, bad = load_verdicts(vdir); M = load_meta(mdir)
    H = [s for s in S if not s['sched']]
    unread = [s for s in H if s['np'] >= 1 and (s['id'] not in V or stale(s, M))]
    if a.prepare:
        os.makedirs(work, exist_ok=True)
        n_cost = a.prepare - a.prepare // 3
        top = [s for s in sorted(unread, key=lambda s: -s['cost']) if s['np'] >= 3][:n_cost]
        rest = sorted((s for s in unread if s not in top), key=lambda s: hashlib.md5(s['id'].encode()).hexdigest())[:a.prepare - len(top)]
        for src in {s['src'] for s in unread} - {s['src'] for s in top + rest}:      # both tools on this computer: read at least one session of each
            best = max((s for s in unread if s['src'] == src), key=lambda s: s['cost'])
            if rest: rest.pop(); top.append(best)
            elif len(top) > 1: top[-1] = best
        tot = 0
        for s, kind in [(s, 'costliest') for s in top] + [(s, 'random') for s in rest]:
            txt = (logs.condense_codex if s['src'] == 'codex' else logs.condense)(s['path']); tot += len(txt)
            open(os.path.join(work, s['id'] + '.txt'), 'w', encoding='utf-8').write(txt)
            json.dump(dict(prompts=s['np'], visible_prompts=txt.count('\nUSER (') + txt.startswith('USER ('), sample=kind, rubric=RUBRIC),
                      open(os.path.join(mdir, s['id'] + '.json'), 'w', encoding='utf-8'))
            v = os.path.join(vdir, s['id'] + '.json')
            if os.path.exists(v): os.remove(v)             # written to older rules, or the session has grown: read afresh
            print(json.dumps(dict(transcript=os.path.join(work, s['id'] + '.txt'), verdict=v, chars=len(txt))))
        print(f'PREPARED {len(top) + len(rest)} sessions ({len(top)} costliest, {len(rest)} at random), about {max(1, round(tot/3500)):,}k tokens to read. Already read: {len(V)}.')
        return
    rf = os.path.join(mdir, 'runs.json'); pf = os.path.join(out, 'plan.json')
    try: runs = [x for x in json.load(open(rf)) if isinstance(x, str)]
    except Exception: runs = []
    try: plan = {k: v for k, v in json.load(open(pf)).items() if k in ('claude', 'codex') and isinstance(v, (int, float)) and v > 0}
    except Exception: plan = {}
    for x in re.findall(r'(claude|codex)\s*=\s*\$?(\d+(?:\.\d+)?)', a.plan.lower()): plan[x[0]] = float(x[1]) if '.' in x[1] else int(x[1])
    if a.plan: json.dump(plan, open(pf, 'w'))
    A, R = aggregate(S, V, M, limits, P, runs)
    A['plan_usd'] = plan
    code = share_code(out); name = share_identity(out, a.name)
    SHARE = f"ai-usage-summary-{slug(name)}-{code}.json" if name else L('(not made yet: your name is needed)', '(još nije napravljena: treba vaše ime)'); A['id'] = code; A['name'] = name
    for f in os.listdir(out):                      # an older file under another name would only confuse
        if f.startswith(('claude-summary', 'ai-usage-summary')) and f.endswith('.json') and f != SHARE: os.remove(os.path.join(out, f))
    steps = next_steps(name)
    if name: json.dump(shareable(A), open(os.path.join(out, SHARE), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    I = iwhy = None
    if len(R) >= 3:
        I, iwhy = load_insights(os.path.join(out, 'insights.json'), R)
        if iwhy: write_digest(os.path.join(mdir, 'digest.json'), A, R)
    open(os.path.join(out, 'report.html'), 'w', encoding='utf-8').write(report(A, R, S, steps, I))
    today = dt.date.today().isoformat()
    if today not in runs: json.dump(sorted(runs + [today])[-60:], open(rf, 'w'))
    shutil.rmtree(work, ignore_errors=True)
    r = A['reading']
    print(L('Sessions', 'Sesija') + f": {nf(A['sessions'])}; " + L('your prompts', 'vaših poruka') + f": {nf(A['prompts'])}; {date(A['first'])} - {date(A['last'])}; " +
          '; '.join(f"{dict(claude='Claude Code', codex='Codex')[k]}: {nf(v['sessions'])}" for k, v in A['by_tool'].items()))
    print(L('Estimated value of use at list prices', 'Procijenjena vrijednost korištenja po cjeniku') + f": {money(A['cost'])}. " + L('Prompts typed into a very long session', 'Poruke upisane u vrlo dugu sesiju') + f": {pc(A['prompts_long_share'])}. " +
          L('Limit hits', 'Nailazaka na ograničenje') + f": {A['limit_hits']['total']}.")
    print('COVERAGE:', coverage(A))
    print(f"Sessions read: {r['sessions_read'] if r else 0}. Not yet read: {len(unread)}.")
    for why, n in bad.items(): print(f'NOTE: {n} verdict files were not used ({why}).' + (' Those sessions count as not read; prepare and read them again.' if why == 'older reading rules' else ''))
    if r: print(L('How the sessions read ended', 'Kako su završile pročitane sesije') + ': ' + ', '.join(f"{tl(k)} {v}" for k, v in r['outcome'].items()) + '. ' +
                L('Corrections per 100 prompts', 'Ispravaka na 100 poruka') + f": {nf(r['corrections_per_100'])}.")
    print(L('WHAT WORKS:', 'ŠTO IDE DOBRO:')); [print(' -', x) for x in [x['text'] for x in (I['strengths'] if I else [])] + working(A)]
    adv = advice(A)
    if I:
        if I['summary']: print(L('THE SHORT VERSION:', 'UKRATKO:'), I['summary'])
        print(L('WHAT TO CHANGE (patterns in their own sessions):', 'ŠTO PROMIJENITI (obrasci iz njihovih sesija):'))
        for i, x in enumerate(I['patterns'], 1): print(f" {i}. {x['title']}: {x['what']} {seen_in(x['sessions'], r['sessions_read'], False)} -> {x['do']}")
        print(L('WHERE THE USE GOES:', 'NA ŠTO ODLAZI KORIŠTENJE:')); [print(f" - {x['title']}: {x['why']} -> {x['do']}") for x in adv if x['group'] == 'setup']
        if I['dropped']: print(f"NOTE: {I['dropped']} items in insights.json were left out because they did not name at least two sessions that were read.")
    else:
        print(L('THREE THINGS FOR NEXT WEEK:', 'TRI STVARI ZA IDUĆI TJEDAN:')); [print(f" {i}. {x['title']}: {x['why']} -> {x['do']}") for i, x in enumerate(next_week(adv), 1)]
    ms = A['monthly']; mm = []
    for key, label, fmt, better, small, floor in month_metrics():
        vals = month_series(ms, key); pr = month_pair(ms, vals)
        if pr: v = judge(vals[pr[0]], vals[pr[1]], better, small, floor); mm.append(f" - {label}: {mname(ms[pr[0]]['month'])} {fmt(vals[pr[0]])} -> {mname(ms[pr[1]]['month'])} {fmt(vals[pr[1]])}" + (f" ({dict(better=L('better', 'bolje'), worse=L('worse', 'lošije'), same=L('about the same', 'otprilike isto'))[v]})" if v else ''))
    if len(ms) >= 3 and mm: print(L('MONTH BY MONTH (last two complete months):', 'MJESEC PO MJESEC (zadnja dva potpuna mjeseca):')); [print(x) for x in mm]
    tr = trend_rows(A['trend'])
    if tr:
        hb, ha = trend_heads(A['trend']); print(L('IS IT GETTING BETTER', 'IDE LI NABOLJE') + f' ({hb} -> {ha}):')
        for _, l, x, y, v, *_ in tr: print(f" - {l}: {x} -> {y}" + (f" ({dict(better=L('better', 'bolje'), worse=L('worse', 'lošije'), same=L('about the same', 'otprilike isto'))[v]})" if v else ''))
        if not A['trend'].get('since'): print('   (First comparison is the last 30 days against the 30 before. Run again in two or three weeks to compare against today.)')
    pl, ph = plan_lines(A)
    if pl:
        print(L('USE IN THE LAST 30 DAYS AGAINST PLAN PRICES:', 'KORIŠTENJE U ZADNJIH 30 DANA U ODNOSU NA CIJENE PLANOVA:')); [print(f" - {x['name']}: {x['phrase']}") for x in pl]
        if not plan: print('PLAN: which plan the person pays for is not in the logs. If they tell you, run again with --plan "claude=<usd a month>,codex=<usd a month>" (only the tools they pay for).')
    if iwhy: print(f"INSIGHTS: {iwhy}. Read {os.path.join(mdir, 'digest.json')}, write {os.path.join(out, 'insights.json')} as references/insights-brief.md says, then run this command again. Until then the report shows general advice only.")
    if unreadable: print(f'NOTE: {unreadable} log files could not be read and are left out; tell the person.')
    if zskip: print(f'NOTE: {zskip} older Codex sessions are stored compressed and could not be read on this computer (needs Python 3.14 or newer, or the zstd program). They are left out; tell the person.')
    if A['unpriced_tokens']:
        print('UNPRICED: ' + ', '.join(f"{m} ({round(n / 1e6, 1)}M tokens)" for m, n in A['unpriced_tokens'].items()) +
              f". Their use is not in the dollar figures. If you can look up the official list price, add it to {os.path.join(out, 'prices.json')} (same fields as references/prices.json) and run again; never guess a price.")
    sd = P.stale_days()
    if sd is not None and sd > 180 and any(h == 'table' for h in P.how.values()):
        print(f'NOTE: some prices come from a list dated {P.as_of}, over six months old. If you can, check the current list prices and put corrections in {os.path.join(out, "prices.json")}.')
    print('report.html:', os.path.join(out, 'report.html'))
    if name: print('file to share:', os.path.join(out, SHARE))
    else: print('NEED_NAME: this computer does not know the person\'s name, so the file for the team view was not written. Ask for their first and last name and run again with --name "<name>".')
    print(L('NEXT STEPS (tell the person):', 'SLJEDEĆI KORACI (reći osobi):')); [print(' -', x) for x in steps]


if __name__ == '__main__':
    main()
