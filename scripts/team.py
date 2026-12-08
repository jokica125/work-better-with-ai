#!/usr/bin/env python3
"""Team view: combines the ai-usage-summary-*.json files people chose to share.

  team.py --out DIR ai-usage-summary-*.json       writes DIR/team.html

A page for the person who leads the team: what to do first, and every chart with one row per person, by name,
so it shows who needs which kind of help. Works with any number of files; with one file it says so.
"""
import sys, os, json, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit, viz
from audit import page, CORR, FIXES, OUTCOMES, OUT_CLS, E, L, tl, nf, money, pc, date, of, signals, RULE_TEXT, copy_block, do_box, month

C = collections.Counter


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('files', nargs='+'); ap.add_argument('--min', type=int, default=1)
    ap.add_argument('--out', default=os.path.join(os.getcwd(), 'work-better-with-ai')); ap.add_argument('--lang', default='hr', choices=['hr', 'en'])
    a = ap.parse_args(); audit.LANG = a.lang
    out = os.path.abspath(os.path.expanduser(a.out)); here = os.path.dirname(os.path.abspath(__file__))
    audit.load_plans([os.path.join(out, 'prices.json'), os.path.join(here, '..', 'references', 'prices.json')])
    viz.PNG_FAIL = L(viz.PNG_FAIL, 'Ovaj preglednik nije uspio spremiti sliku. Napravite snimku zaslona.')
    try: sys.stdout.reconfigure(encoding='utf-8')
    except Exception: pass
    latest = {}; old = []
    for i, f in enumerate(a.files):                      # one file per person: the newest wins
        try: p = json.load(open(f, encoding='utf-8'))
        except Exception: old.append(os.path.basename(f)); continue
        if p.get('version') != audit.VERSION: old.append(os.path.basename(f)); continue
        k = p.get('id') or f'file{i}'
        if k not in latest or p.get('generated', '') >= latest[k].get('generated', ''): latest[k] = p
    P = sorted(latest.values(), key=lambda p: -(p['cost'] or 0)); n = len(P)
    if old: print('NOTE: these files were made by another version of the analysis and are left out; ask their owners to run it again: ' + ', '.join(old))
    if not n: sys.exit('NO_FILES: none of the files could be used.')
    if n < a.min: sys.exit(f'TOO_FEW: {n} summaries, the minimum asked for is {a.min}.')
    # ----- who is who: the name they put on their file; without one, a number and their file's code
    anon = 0; names = C(p.get('name') for p in P if p.get('name'))
    if any(not p.get('name') for p in P): print('NOTE: ' + str(sum(1 for p in P if not p.get('name'))) + ' of the files carry no name (made by an older version of the analysis); they are shown as "Person N". Ask their owners to run the analysis again.')
    for p in P:
        if p.get('name'): p['_n'] = p['name'] + (f" ({p.get('id')})" if names[p['name']] > 1 else '')
        else: anon += 1; p['_n'] = L(f'Person {anon}', f'Osoba {anon}') + (f" ({p.get('id')})" if p.get('id') else '')
    R = [p['reading'] for p in P if p.get('reading')]
    cost = sum(p['cost'] or 0 for p in P)
    tools = set()
    for p in P: tools |= set(p.get('by_tool') or {})
    audit.AIMODE = 'both' if len(tools) > 1 else ('codex' if tools == {'codex'} else 'claude')
    pool = lambda key: sum((C(r.get(key) or {}) for r in R), C())
    tot = lambda key: sum(r.get(key) or 0 for r in R)
    rd = lambda p: p.get('reading') or {}
    title = L('How the team uses §AI§', 'Kako tim koristi §AI§')
    b = [f"<h1>{title}</h1><p class='sub'>{L('people', 'osoba')}: {n} · {L('sessions', 'sesija')}: {nf(sum(p['sessions'] for p in P))} · {L('prompts', 'poruka')}: {nf(sum(p['prompts'] for p in P))} · {L('sessions read', 'pročitanih sesija')}: {nf(tot('sessions_read'))} · {L('estimated value of use', 'procijenjena vrijednost korištenja')}: {money(cost)}</p>",
         "<p class='priv'>" + L("Built from the files people sent. Every chart shows each person by the name on their file. The files hold counts and categories of findings; no session titles and no messages. People do different work and most findings come from a sample of each person's sessions, so use this to decide who needs which kind of help, not to rank people.",
                                "Složeno iz datoteka koje su ljudi poslali. Svaki graf prikazuje svaku osobu pod imenom s njezine datoteke. U datotekama su brojke i kategorije nalaza; nema naslova sesija ni poruka. Ljudi rade različite poslove, a većina nalaza dolazi iz uzorka sesija svake osobe, pa ovo služi za odluku kome treba koja pomoć, a ne za rangiranje ljudi.") + "</p>"]
    per = ', '.join(sorted({f"{date(p['first'])}–{date(p['last'])}" for p in P}))
    # ----- the short version
    long_p = sum((p['prompts_long_share'] or 0) * p['prompts'] for p in P) / max(1, sum(p['prompts'] for p in P))
    hits = sum(p['limit_hits']['total'] for p in P)
    lead = []; m = []
    if R:
        oc = pool('outcome'); sr = tot('sessions_read'); done = oc['finished'] + oc['mostly finished']
        corr = pool('corrections_by_cause'); cl = dict(CORR); nc = sum(corr.values()); pr = tot('prompts_read')
        m.append(viz.metric(nf(done), L('sessions read ended finished or mostly finished', 'pročitanih sesija završilo je dovršeno ili uglavnom dovršeno'), 'good' if done >= 0.85 * sr else '', '', audit.outcome_dots(oc), L(f'of {sr}', f'od {sr}')))
        if pr: m.append(viz.metric(nf(round(100 * tot('corrections') / pr, 1)), L('corrections of the assistant per 100 prompts', 'ispravaka asistenta na 100 poruka')))
        if nc >= 10:
            k, v = corr.most_common(1)[0]
            lead.append(L(f"The most common reason people correct the assistant: {tl(cl.get(k, k)).lower()} ({pc(round(100 * v / nc))} of corrections).", f"Najčešći razlog zbog kojeg ljudi ispravljaju asistenta: {tl(cl.get(k, k)).lower()} ({pc(round(100 * v / nc))} ispravaka)."))
        fx = pool('assistant_fix_themes')
        k, v = max(((k, v) for k, v in fx.items() if k != 'other'), key=lambda x: x[1], default=(None, 0))
        if k and v >= 2: lead.append(L(f"What the assistant most often should have done differently: {tl(dict(FIXES)[k]).lower()} ({of(v, sr)} sessions read).", f"Što je asistent najčešće trebao napraviti drugačije: {tl(dict(FIXES)[k]).lower()} ({of(v, sr)} pročitanih sesija)."))
    m.append(viz.metric(pc(round(long_p)), L('of prompts typed into a very long session', 'poruka upisano je u vrlo dugu sesiju'), 'warn' if long_p > 25 else '', '', viz.stack([(L('in very long sessions', 'u vrlo dugim sesijama'), round(long_p), 's2'), (L('elsewhere', 'drugdje'), 100 - round(long_p), 'o5')], pc, thin=True, legend=False)))
    m.append(viz.metric(nf(hits), L('times a usage limit was hit', 'nailazaka na ograničenje'), 'warn' if hits >= 3 else ''))
    levers = [(sum(p.get('long_history_cost') or 0 for p in P), L('re-reading long history in very long sessions', 'ponovno čitanje duge povijesti u vrlo dugim sesijama')),
              (sum(p.get('helper_smaller_model_scenario') or 0 for p in P), L('helper agents (scenario: the same work on a smaller model)', 'pomoćni agenti (scenarij: isti posao na manjem modelu)')),
              (sum(p.get('cold_restart_cost') or 0 for p in P), L('coming back to a large session after a long break', 'povratak u veliku sesiju nakon duže pauze'))]
    v, what = max(levers)
    if cost and v > 0.03 * cost: lead.append(L(f"The largest lever on use: {what}, about {money(v)} ({pc(round(100 * v / cost))} of the estimate).", f"Najveća poluga za manje korištenje: {what}, oko {money(v)} ({pc(round(100 * v / cost))} procjene)."))
    if lead: b.append(f"<p class='lead'>{E(' '.join(lead))}</p>")
    b.append(viz.fig("<div class='score'>" + viz.metric(money(cost), L('estimated value of use at list prices', 'procijenjena vrijednost korištenja po cjeniku')) + ''.join(m) + '</div>' + (audit.outcome_legend(pool('outcome')) if R else ''), 'team-overview', False))
    b.append("<p class='note'>" + L('Dollar figures are estimates at list prices, not bills. ', 'Iznosi u dolarima procjena su po cjeniku, a ne računi. ') + L('Periods covered: ', 'Obuhvaćena razdoblja: ') + E(per) + ('. ' + L('The periods differ, so totals mix different stretches of time.', 'Razdoblja se razlikuju, pa zbrojevi miješaju različita vremena.') if len({(p['first'], p['last']) for p in P}) > 1 else '.') + "</p>")
    if n == 1:
        b.append("<div class='card'><h3>" + L('One person: not enough for a team priority', 'Jedna osoba: premalo za timski prioritet') + "</h3><p>" +
                 L('This is one person\'s summary shown in the team layout. Collect more files before deciding what the team should practise.', 'Ovo je sažetak jedne osobe u timskom prikazu. Prije odluke što tim treba uvježbati prikupite još datoteka.') + "</p></div>")

    # ----- people at a glance
    mxc = max((p['cost'] or 0 for p in P), default=1) or 1
    c100s = [rd(p).get('corrections_per_100') for p in P if rd(p).get('corrections_per_100') is not None]; mx100 = max(c100s, default=1) or 1
    rows = []
    for p in P:
        r = rd(p); oc = r.get('outcome') or {}
        wk = [w.get('cost') or 0 for w in (p.get('weekly') or [])][-26:]
        rows.append(f"<tr><td class='name'>{E(p['_n'])}</td><td>{viz.ibar(p['cost'] or 0, mxc, money(p['cost'] or 0))}</td><td class='r'>{nf(p['sessions'])}</td>" +
                    f"<td style='min-width:150px'>{viz.stack([(tl(k), oc.get(k, 0), OUT_CLS[k]) for k in OUTCOMES], nf, thin=True, legend=False) if oc else '·'}</td>" +
                    f"<td>{viz.ibar(r['corrections_per_100'], mx100, nf(r['corrections_per_100']), 'user') if r.get('corrections_per_100') is not None else '·'}</td>" +
                    f"<td>{viz.ibar(p['prompts_long_share'] or 0, 100, pc(p['prompts_long_share'] or 0))}</td><td class='r'>{nf(p['limit_hits']['total'])}</td><td>{viz.spark(wk)}</td></tr>")
    b.append(viz.fig(f"<h2>{L('People at a glance', 'Ljudi na prvi pogled')}</h2><p class='h2sub'>{L('One row per person, largest use first.', 'Jedan red po osobi, najveće korištenje prvo.')}</p><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th><th>{L('Est. value of use', 'Procj. vrijednost korištenja')}</th><th class='r'>{L('Sessions', 'Sesija')}</th><th>{L('How the sessions read ended', 'Kako su završile pročitane sesije')}</th><th>{L('Corrections per 100 prompts', 'Ispravaka na 100 poruka')}</th><th>{L('Prompts in very long sessions', 'Poruke u vrlo dugim sesijama')}</th><th class='r'>{L('Limit hits', 'Ograničenja')}</th><th>{L('Last 26 weeks', 'Zadnjih 26 tjedana')}</th></tr>" + ''.join(rows) + '</table></div>' +
             (audit.outcome_legend(pool('outcome')) if R else ''), 'people'))

    # ----- who needs what: one cell per person and pattern
    sig = {p['_n']: signals(p) for p in P}
    def cell(p, key, a, bk, pct=None):
        if pct is not None: return viz.heat_cell(pct / 100, pc(pct), key in sig[p['_n']], cap=0.8)
        if not bk: return viz.heat_cell(None, '')
        return viz.heat_cell(a / bk, f'{a}/{bk}', key in sig[p['_n']] and a >= 2)
    chk = lambda p: rd(p).get('checked') or {}
    cols = [(L('First message left something out', 'Prva poruka nešto izostavi'), lambda p: cell(p, 'brief', rd(p).get('brief_gap_sessions') or 0, rd(p).get('brief_judged'))),
            (L('Result accepted unchecked', 'Rezultat prihvaćen bez provjere'), lambda p: cell(p, 'evidence', chk(p).get('no', 0), chk(p).get('no', 0) + chk(p).get('yes', 0))),
            (L('Unrelated tasks in one session', 'Nepovezani zadaci u jednoj sesiji'), lambda p: cell(p, 'split', rd(p).get('split_sessions') or 0, rd(p).get('sessions_read'))),
            (L('Had to repeat an instruction', 'Ponavljanje iste upute'), lambda p: cell(p, 'rules', rd(p).get('repeated_sessions') or 0, rd(p).get('sessions_read'))),
            (L('Prompts in very long sessions', 'Poruke u vrlo dugim sesijama'), lambda p: cell(p, 'split', 0, 0, p['prompts_long_share'] or 0)),
            (L('Use by helper agents', 'Korištenje pomoćnih agenata'), lambda p: cell(p, 'helpers', 0, 0, p.get('helper_share') or 0)),
            (L('Stopped the assistant, per 100 prompts', 'Zaustavljanja asistenta na 100 poruka'), lambda p: viz.heat_cell((p['stops_per_100'] or 0) / 100, nf(p['stops_per_100']), 'stops' in sig[p['_n']], cap=0.3) if p.get('stops_per_100') is not None else viz.heat_cell(None, ''))]
    b.append(f"<h2>{L('Who needs what', 'Kome što treba')}</h2><p class='h2sub'>{L('The darker the cell, the more often the pattern shows for that person. A framed cell passed the threshold at which their own report recommends a change.', 'Što je polje tamnije, obrazac se kod te osobe češće vidi. Uokvireno polje prešlo je prag na kojem i njezin vlastiti izvještaj preporučuje promjenu.')}</p>" +
             viz.fig(f"<h3>{L('Habits of the person', 'Navike osobe')}</h3><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th>" + ''.join(f"<th class='c'>{E(h)}</th>" for h, _ in cols) + '</tr>' +
             ''.join(f"<tr><td class='name'>{E(p['_n'])}</td>" + ''.join(f(p) for _, f in cols) + '</tr>' for p in P) + '</table></div>', 'habits') +
             "<p class='note'>" + L('Fractions are sessions read (for example 4/31: in 4 of the 31 sessions where it could be judged).', 'Razlomci su pročitane sesije (na primjer 4/31: u 4 od 31 sesije u kojoj se to moglo procijeniti).') + '</p>')
    if R:
        fk = [k for k, _ in FIXES if k != 'other']
        b.append(viz.fig(f"<h3>{L('Where the assistant let them down', 'Gdje je asistent zakazao')}</h3><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th>" + ''.join(f"<th class='c'>{E(tl(dict(FIXES)[k]))}</th>" for k in fk) + '</tr>' +
                 ''.join(f"<tr><td class='name'>{E(p['_n'])}</td>" + ''.join(cell(p, 'fix:' + k, (rd(p).get('assistant_fix_themes') or {}).get(k, 0), rd(p).get('sessions_read')) for k in fk) + '</tr>' for p in P) + '</table></div>', 'assistant') +
                 "<p class='note'>" + L('The main thing the assistant should have done differently, counted in sessions read. Shared instructions help here more than individual coaching.', 'Glavna stvar koju je asistent trebao napraviti drugačije, brojeno u pročitanim sesijama. Ovdje više pomažu zajedničke upute nego rad s pojedincem.') + '</p>')

    # ----- one next step per person
    def evidence(p, k, s):
        if s.get('a') is not None and s.get('b'): return of(s['a'], s['b']) + L(' sessions read', ' pročitanih sesija')
        if k == 'split': return pc(p['prompts_long_share'] or 0) + L(' of prompts in very long sessions', ' poruka u vrlo dugim sesijama')
        if k == 'helpers': return pc(p.get('helper_share') or 0) + L(' of use goes to helper agents', ' korištenja ide na pomoćne agente')
        if k == 'limits': return L(f"{p['limit_hits']['total']} limit hits", f"{p['limit_hits']['total']} nailazaka na ograničenje")
        if k == 'stops': return nf(p.get('stops_per_100') or 0) + L(' stops per 100 prompts', ' zaustavljanja na 100 poruka')
        if k == 'cold': return money(p.get('cold_restart_cost') or 0) + L(' re-loading history after breaks', ' za ponovno učitavanje povijesti nakon pauza')
        if k == 'tools': return pc(p.get('tool_error_rate') or 0) + L(' of tool calls failed', ' poziva alata palo je')
        return ''
    def strength(p):
        r = rd(p); n = r.get('sessions_read') or 0; oc = r.get('outcome') or {}; done = oc.get('finished', 0) + oc.get('mostly finished', 0)
        if n >= 5 and done >= 0.85 * n: return L(f'gets work over the line ({of(done, n)} sessions read)', f'dovodi posao do kraja ({of(done, n)} pročitanih sesija)')
        yes, no = chk(p).get('yes', 0), chk(p).get('no', 0)
        if yes >= 5 and yes >= 0.7 * (yes + no): return L(f'checks the result before accepting it ({of(yes, yes + no)})', f'provjerava rezultat prije prihvaćanja ({of(yes, yes + no)})')
        j = r.get('brief_judged') or 0
        if j >= 5 and (r.get('brief_gap_sessions') or 0) <= 0.1 * j: return L('first messages carry what is needed', 'prve poruke sadrže što treba')
        if (p['prompts_long_share'] or 0) < 10 and p['prompts'] >= 20: return L('rarely works in very long sessions', 'rijetko radi u vrlo dugim sesijama')
        return '·'
    rows = []
    for p in P:
        pick = audit.next_week(audit.advice(p))[:1]
        if pick: x = pick[0]; rows.append(f"<tr><td class='name'>{E(p['_n'])}</td><td><b>{E(x['title'])}</b></td><td>{E(evidence(p, x['key'], sig[p['_n']][x['key']]))}</td><td>{E(strength(p))}</td></tr>")
        else: rows.append(f"<tr><td class='name'>{E(p['_n'])}</td><td>{L('nothing stands out yet', 'zasad ništa ne odskače')}</td><td></td><td>{E(strength(p))}</td></tr>")
    b.append(viz.fig(f"<h2>{L('The next step for each person', 'Sljedeći korak za svaku osobu')}</h2><p class='h2sub'>{L('The one thing each person would gain most from, by their own report, and what already goes well. A starting point for a conversation with them.', 'Jedna stvar od koje bi svaka osoba imala najviše koristi, prema njezinu vlastitom izvještaju, i ono što joj već ide dobro. Polazište za razgovor s njom.')}</p><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th><th>{L('Work on next', 'Na čemu raditi')}</th><th>{L('Why', 'Zašto')}</th><th>{L('Already goes well', 'Već ide dobro')}</th></tr>" + ''.join(rows) + '</table></div>', 'next-steps'))

    # ----- is the team getting better: who moved which way, then every measure over the months
    mk = [x for x in audit.month_metrics() if x[3]]
    word = dict(better=L('better', 'bolje'), worse=L('worse', 'lošije'))
    def grid(mode):
        rows = []
        for pi, p in enumerate(P):
            ms = p.get('monthly') or []; t = p.get('trend') or {}; cells = ''; nb = nw = 0; got = False
            if mode == 'month' and len(ms) < 3: continue
            if mode == 'since':
                if not t.get('since'): continue
                tr = {r[0]: r for r in audit.trend_rows(t)}
            for key, label, fmt, better, small, floor in mk:
                if mode == 'month':
                    vals = audit.month_series(ms, key); pr = audit.month_pair(ms, vals)
                    if not pr: cells += "<td class='dg' style='color:var(--mut)'>·</td>"; continue
                    x, y = vals[pr[0]], vals[pr[1]]; v = audit.judge(x, y, better, small, floor); was = audit.mname(ms[pr[0]]['month']); now = audit.mname(ms[pr[1]]['month'])
                else:
                    if key not in tr: cells += "<td class='dg' style='color:var(--mut)'>·</td>"; continue
                    v, x, y = tr[key][4], tr[key][5], tr[key][6]; was = L('before', 'prije'); now = L('since', 'od tada')
                got = True; nb += v == 'better'; nw += v == 'worse'
                cells += f"<td class='dg {v if v in word else ''}' title='{E(label)}: {E(was)} {E(fmt(x))}, {E(now)} {E(fmt(y))}'><b>{E(fmt(y))}</b> {audit.arrow(x, y)}<small>{E(was)} {E(fmt(x))}</small></td>"
            if not got: continue
            summ = (f"<span class='tag better'>{nb} {word['better']}</span>" if nb else '') + (f"<span class='tag worse'>{nw} {word['worse']}</span>" if nw else '') or f"<span class='tag same'>{L('no clear change', 'bez jasne promjene')}</span>"
            sub = f"<small class='note' style='display:block;font-weight:400'>{L('since', 'od')} {E(date(t['since']))}</small>" if mode == 'since' else ''
            rows.append(f"<tr data-p='{pi}'><td class='name'>{E(p['_n'])}{sub}</td><td>{summ}</td>{cells}</tr>")
        if not rows: return ''
        return f"<div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th><th>{L('Direction', 'Smjer')}</th>" + ''.join(f'<th>{E(x[1])}</th>' for x in mk) + '</tr>' + ''.join(rows) + '</table></div>'
    gm, gs = grid('month'), grid('since')
    if gm or gs:
        tabs = ''
        if gm and gs: tabs = f"<div class='tabs'><button class='copy cur' onclick=\"sw(this,'g-month')\">{L('Last two complete months', 'Zadnja dva potpuna mjeseca')}</button><button class='copy' onclick=\"sw(this,'g-since')\">{L('Since each person’s last report', 'Od zadnjeg izvještaja svake osobe')}</button></div>"
        panes = (f"<div class='pane' id='g-month'>{gm}</div>" if gm else '') + (f"<div class='pane' id='g-since'{' style=\"display:none\"' if gm else ''}>{gs}</div>" if gs else '')
        b.append(viz.fig(f"<h2>{L('Is the team getting better', 'Ide li timu nabolje')}</h2><p class='h2sub'>" +
                         (L('Each cell: the last complete month, an arrow for which way the number went, and the month before in small print. ', 'U svakom polju: zadnji potpuni mjesec, strelica za smjer u kojem se broj pomaknuo i sitno mjesec prije. ') if gm else L('Each cell: the time since that person’s last report against the same number of days before it. ', 'U svakom polju: razdoblje od zadnjeg izvještaja te osobe u odnosu na jednako dugo razdoblje prije. ')) +
                         L('Green is a change for the better, red for the worse; no colour means too small a change to call. Measures from reading need at least three sessions read in each period.', 'Zeleno je promjena nabolje, crveno nagore; bez boje znači da je promjena premala za zaključak. Mjere iz čitanja traže barem tri pročitane sesije u svakom razdoblju.') + '</p>' + tabs + panes, 'direction'))
    months = sorted({x['month'] for p in P for x in p.get('monthly') or []})
    if len(months) >= 3:
        flag = lambda m: [bool(x.get('partial')) for p in P for x in p.get('monthly') or [] if x['month'] == m]
        cut = any(flag(months[-1]))                      # an incomplete month would read as a drop, so the charts stop at the last complete one
        if cut: months = months[:-1]
        if len(months) > 3 and all(flag(months[0])): months = months[1:]
        many = len(P) > 8; xl = [audit.mname(m) for m in months]; charts = []; pale = False
        for key, label, fmt, better, small, floor in mk:
            ser = []
            for pi, p in enumerate(P):
                ms = p.get('monthly') or []; d = dict(zip([x['month'] for x in ms], audit.month_series(ms, key)))
                ser.append((p['_n'], f's{pi + 1}', [d.get(m) for m in months], str(pi)))
            summ = None
            if many:
                med = []
                for i in range(len(months)):
                    vs = sorted(s[2][i] for s in ser if s[2][i] is not None); med.append(None if not vs else (vs[len(vs) // 2] if len(vs) % 2 else (vs[len(vs) // 2 - 1] + vs[len(vs) // 2]) / 2))
                summ = (L('team median', 'medijan tima'), med)
            c = viz.lines(ser, xl, fmt, pale, summ)
            if c: charts.append(viz.fig(f"<h3>{E(label)}</h3>" + c, 'trend-' + key))
        if charts:
            b.append(f"<h3>{L('Every measure, month by month', 'Svaka mjera, mjesec po mjesec')}</h3><p class='note'>" +
                     (L('One grey line per person and the team median in black; point at a name in any table to see that person’s line.', 'Jedna siva linija po osobi i medijan tima crno; pokažite na ime u bilo kojoj tablici da vidite liniju te osobe.') if many else
                      L('One line per person, all on the same scale. Point at a name or a line to follow that person through every chart.', 'Jedna linija po osobi, sve u istom mjerilu. Pokažite na ime ili liniju da tu osobu pratite kroz sve grafove.')) +
                     (L(' The current month is left out because it is not complete yet.', ' Tekući mjesec nije prikazan jer još nije potpun.') if cut else '') + "</p><div class='two'>" + ''.join(f'<div>{c}</div>' for c in charts) + '</div>')

    # ----- what to do first, with names
    seen = collections.defaultdict(list)
    for p in P:
        for k in sig[p['_n']]: seen[k].append(p['_n'])
    r = None
    if R: r = dict(sessions_read=tot('sessions_read'), brief_gap_sessions=tot('brief_gap_sessions'), brief_judged=tot('brief_judged'), checked=dict(pool('checked')), split_sessions=tot('split_sessions'), repeated_sessions=tot('repeated_sessions'))
    cards = []
    def add(key, h, why, do, amt='', cap=''): cards.append((len(seen[key]), h, why, do, seen[key], amt, cap))
    if r:
        no, yes = r['checked'].get('no', 0), r['checked'].get('yes', 0)
        if seen['brief']: add('brief', L('Practise the first message', 'Uvježbajte prvu poruku'),
                              L(f"In {of(r['brief_gap_sessions'], r['brief_judged'])} sessions where it could be judged, something missing from the first message led to rework.", f"U {of(r['brief_gap_sessions'], r['brief_judged'])} sesija u kojima se to moglo procijeniti, nešto što je nedostajalo u prvoj poruci dovelo je do ponovnog rada."),
                              L('Everyone rewrites one recent first message with four things: the result wanted, who it is for, what is already there, one check that it is done.', 'Svatko prepiše jednu svoju nedavnu prvu poruku s četiri stvari: koji rezultat želi, za koga je, što već ima i jedna provjera da je gotovo.'))
        if seen['evidence']: add('evidence', L('Check before accepting', 'Provjera prije prihvaćanja'),
                                 L(f"In {of(no, no + yes)} sessions where it could be judged, work was called done without the result being checked.", f"U {of(no, no + yes)} sesija u kojima se to moglo procijeniti, posao je proglašen gotovim bez provjere rezultata."),
                                 L('Agree one sentence everyone uses before accepting ("show me how you checked this") and add it to the shared instructions.', 'Dogovorite jednu rečenicu koju svi koriste prije prihvaćanja („pokaži kako si ovo provjerio”) i dodajte je u zajedničke upute.'))
        if seen['split']: add('split', L('One goal per session', 'Jedan cilj po sesiji'),
                              L(f"In {of(r['split_sessions'], r['sessions_read'])} sessions read, unrelated tasks were mixed in one session; {pc(round(long_p))} of prompts go into very long sessions.", f"U {of(r['split_sessions'], r['sessions_read'])} pročitanih sesija u jednoj su se sesiji miješali nepovezani zadaci; {pc(round(long_p))} poruka odlazi u vrlo duge sesije."),
                              L('Practise the handover note (decisions, files, checks done, open questions, next step) and starting fresh with it.', 'Uvježbajte bilješku za nastavak (odluke, datoteke, napravljene provjere, otvorena pitanja, sljedeći korak) i novi početak s njom.'), money(levers[0][0]), L('cost of long history', 'trošak duge povijesti'))
        if seen['rules']: add('rules', L('Write shared standing instructions', 'Napišite zajedničke stalne upute'),
                              L(f"In {of(r['repeated_sessions'], r['sessions_read'])} sessions read people had to repeat an instruction.", f"U {of(r['repeated_sessions'], r['sessions_read'])} pročitanih sesija ljudi su morali ponoviti uputu."),
                              L('Each person brings the three instructions they repeat most; write the common ones once and load them for everyone.', 'Svatko donese tri upute koje najčešće ponavlja; zajedničke napišite jednom i učitajte svima.'))
    elif seen['split']: add('split', L('One goal per session', 'Jedan cilj po sesiji'), L('A large share of prompts is typed into very long sessions.', 'Velik udio poruka upisuje se u vrlo duge sesije.'), L('Practise the handover note and starting fresh with it.', 'Uvježbajte bilješku za nastavak i novi početak s njom.'), money(levers[0][0]), L('cost of long history', 'trošak duge povijesti'))
    if seen['helpers']:
        sub = sum(p.get('helper_cost') or 0 for p in P)
        add('helpers', L('Set a model for helper agents', 'Odredite model za pomoćne agente'),
            L(f"Helper agents account for {pc(round(100 * sub / max(1, cost)))} of estimated use, about {money(sub)}.", f"Na pomoćne agente otpada {pc(round(100 * sub / max(1, cost)))} procijenjene potrošnje, oko {money(sub)}."),
            L('Try a team default: a smaller model for searching, reading and checking, the large one for judgement. Check that results hold.', 'Isprobajte timsko pravilo: manji model za pretraživanje, čitanje i provjere, veliki za prosudbu. Provjerite drže li rezultati.'), money(levers[1][0]), L('less in the smaller-model scenario', 'manje u scenariju s manjim modelom'))
    if seen['limits']: add('limits', L('Usage limits', 'Ograničenja korištenja'), L(f"The team ran into a limit {hits} times.", f"Tim je na ograničenje naišao {hits} puta."),
                           L('Look at very long sessions and helper agents first, then at the plan size.', 'Prvo pogledajte vrlo duge sesije i pomoćne agente, a tek onda veličinu paketa.'), f'{hits}×', L('a limit was hit', 'nailazak na ograničenje'))
    if seen['cold']: add('cold', L('Coming back after a break', 'Povratak nakon pauze'),
                         L(f"People came back to a large session after more than an hour {nf(sum(p.get('cold_restarts') or 0 for p in P))} times, and its history had to be loaded again.", f"Ljudi su se nakon više od sat vremena vratili u veliku sesiju {nf(sum(p.get('cold_restarts') or 0 for p in P))} puta, pa se njezina povijest morala učitati iznova."),
                         L('Agree a habit: after a break, continue in a new session from a handover note unless the old context is still needed.', 'Dogovorite naviku: nakon pauze nastaviti u novoj sesiji iz bilješke za nastavak, osim ako stari kontekst još treba.'), money(levers[2][0]), L('re-loading history', 'ponovno učitavanje povijesti'))
    cards.sort(key=lambda x: -x[0])
    b.append(f"<h2>{L('What to do first, as a team', 'Što prvo napraviti kao tim')}</h2><p class='h2sub'>{L('Ordered by how many people show the pattern.', 'Poredano po tome kod koliko se ljudi obrazac vidi.')}</p>")
    for i, (k, h, why, do, who, amt, cap) in enumerate(cards[:6], 1):
        b.append(f"<div class='card lev'><div><h3><span class='num'>{i}</span>{E(h)}</h3><p>{E(why)}</p>{do_box(do)}<p class='chk'>{L('Shows with', 'Vidi se kod')} {of(k, n)}: {E(', '.join(who))}.</p></div>" + (f"<div class='amt'>{E(amt)}<small>{E(cap)}</small></div>" if amt else '<div></div>') + '</div>')
    if not cards: b.append(f"<p>{L('The evidence does not support a training priority yet.', 'Iz dostupnih podataka zasad ne proizlazi prioritet za vježbu.')}</p>")
    if R:
        fx = pool('assistant_fix_themes'); sr = tot('sessions_read')
        rules = [L(*RULE_TEXT[k]) for k, c in fx.most_common() if k in RULE_TEXT and c >= 2 and c >= 0.1 * sr]
        if rules: b.append(f"<h3>{L('Shared instructions to try', 'Zajedničke upute koje vrijedi isprobati')}</h3><p class='note'>{L('From what the assistant most often got wrong across the team. Put them where every session loads them.', 'Iz onoga u čemu je asistent najčešće griješio kod cijelog tima. Stavite ih tamo gdje ih učitava svaka sesija.')}</p>" + copy_block(rules))

    # ----- corrections: who corrects what
    if R and sum(pool('corrections_by_cause').values()):
        corr = pool('corrections_by_cause'); ck = [k for k, _ in corr.most_common()]
        cl = dict(CORR); lab = lambda k: L('The person changed what they wanted', 'Osoba je promijenila što želi') if k == 'changed_mind' else tl(cl.get(k, k))
        def crow(name, cc):
            t = sum(cc.values())
            return f"<tr><td class='name'>{E(name)}</td>" + ''.join(viz.heat_cell(cc.get(k, 0) / t if t else None, nf(cc.get(k, 0)), cap=0.4) for k in ck) + f"<td class='r'>{nf(t)}</td></tr>"
        b.append(viz.fig(f"<h2>{L('What people correct the assistant for', 'Zbog čega ljudi ispravljaju asistenta')}</h2><p class='h2sub'>{L('Count of corrections in the sessions read; shading is the share within that person.', 'Broj ispravaka u pročitanim sesijama; sjena je udio unutar te osobe.')}</p><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th>" + ''.join(f"<th class='c'>{E(lab(k))}</th>" for k in ck) + f"<th class='r'>{L('All', 'Ukupno')}</th></tr>" +
                 ''.join(crow(p['_n'], rd(p).get('corrections_by_cause') or {}) for p in P if rd(p)) + (crow(L('Whole team', 'Cijeli tim'), corr) if n > 1 else '') + '</table></div>', 'corrections'))

    # ----- kinds of work, per person and together
    if R:
        wm = collections.defaultdict(C)
        for x in R:
            for k, v in (x.get('work_mix') or {}).items(): wm[k].update({a2: c for a2, c in v.items() if isinstance(c, (int, float))})
        kinds = [k for k, _ in sorted(wm.items(), key=lambda x: -x[1]['sessions'])][:8]; kc = {k: f's{i + 1}' for i, k in enumerate(kinds)}
        b.append(viz.fig(f"<h2>{L('What the assistant is used for, and how it goes', 'Za što se asistent koristi i kako ide')}</h2><p class='h2sub'>{L('Sessions read, by kind of work.', 'Pročitane sesije, po vrsti posla.')}</p><div class='wrap'><table>" +
                 ''.join(f"<tr><td class='name'>{E(p['_n'])}</td><td style='width:75%'>{viz.stack([(tl(k), ((rd(p).get('work_mix') or {}).get(k) or {}).get('sessions', 0), kc[k]) for k in kinds], nf, legend=False)}</td></tr>" for p in P if rd(p)) +
                 '</table></div>' + viz.legend([(tl(k), kc[k]) for k in kinds]) + audit.kinds_table(wm), 'kinds'))

    # ----- use
    b.append(f"<h2>{L('Where the use goes', 'Na što odlazi korištenje')}</h2>")
    wk = collections.defaultdict(dict); lw = C()
    for p in P:
        for w in p.get('weekly') or []: wk[w['week']][p['_n']] = w.get('cost') or 0
        lw.update(p.get('limit_weeks') or {})
    if len(wk) >= 4:
        top = [p['_n'] for p in P[:7]]; rest = len(P) > 7
        ser = [f's{i + 1}' for i in range(len(top))] + (['s9'] if rest else [])
        data = [(w, [wk[w].get(nm, 0) for nm in top] + ([sum(v for k, v in wk[w].items() if k not in top)] if rest else [])) for w in sorted(wk)]
        b.append(viz.fig(f"<h3>{L('Week by week, by person', 'Tjedan po tjedan, po osobi')}</h3>" + viz.weekbars(data, money, dict(lw), L('limit hits', 'nailazaka na ograničenje'), month, series=ser) +
                 viz.legend(list(zip(top, ser)) + ([(L('others', 'ostali'), 's9')] if rest else [])) + ("<p class='note'>" + L('Red dots: weeks in which someone hit a usage limit, with how many times.', 'Crvene točke: tjedni u kojima je netko naišao na ograničenje, s brojem nailazaka.') + '</p>' if lw else ''), 'weeks'))
    mc = C()
    for p in P: mc.update(p.get('model_cost') or {})
    models = [k for k, _ in mc.most_common(7)]; mcl = {k: f's{i + 1}' for i, k in enumerate(models)}
    def mparts(p):
        d = p.get('model_cost') or {}; o = sum(v for k, v in d.items() if k not in mcl)
        return [(k, d.get(k, 0), mcl[k]) for k in models] + ([(L('other', 'ostalo'), o, 's9')] if o else [])
    b.append(viz.fig(f"<h3>{L('By model, by person', 'Po modelu, po osobi')}</h3><div class='wrap'><table>" + ''.join(f"<tr><td class='name'>{E(p['_n'])}</td><td style='width:68%'>{viz.stack(mparts(p), money, scale=mxc, legend=False)}</td><td class='r'>{money(p['cost'] or 0)}</td></tr>" for p in P) + '</table></div>' +
             viz.legend([(k, mcl[k]) for k in models] + ([(L('other', 'ostalo'), 's9')] if len(mc) > 7 else [])), 'models'))
    # ----- is what is paid for being used; limits by day
    rows = []; last = max(p['last'] for p in P)
    for p in P:
        lines, h30 = audit.plan_lines(p)
        for i, x in enumerate(lines):
            say = (L('barely used: less than a plan costs', 'jedva se koristi: manje nego što stoji plan') if x['low'] else L('often at the limit: habits first, then a larger plan', 'često na ograničenju: prvo navike, pa veći plan') if h30 >= 3 and not i else '' if x['unpriced'] or i else L('in use', 'koristi se'))
            rows.append(f"<tr><td class='name'>{E(p['_n']) if not i else ''}</td><td>{E(x['name'])}</td><td>{E(x['phrase'])}</td><td class='r'>{nf(h30) if not i else ''}</td><td>{E(say)}</td></tr>")
    if rows:
        b.append(viz.fig(f"<h3>{L('Is what you pay for being used', 'Koristi li se ono što se plaća')}</h3><p class='note'>{L('Each person: use in their last 30 days at list prices, against what a monthly plan costs. Where a person said which plan they have, that plan is used; otherwise the listed plans serve as a yardstick.', 'Svaka osoba: korištenje u njezinih zadnjih 30 dana po cjeniku, u odnosu na cijenu mjesečnog plana. Gdje je osoba rekla koji plan ima, koristi se taj; inače kao mjerilo služe planovi s cjenika.')}</p><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th><th>{L('Tool', 'Alat')}</th><th>{L('Last 30 days', 'Zadnjih 30 dana')}</th><th class='r'>{L('Limit hits in those days', 'Nailazaka na ograničenje u tim danima')}</th><th>{L('Reading', 'Što to znači')}</th></tr>" + ''.join(rows) + '</table></div>', 'plans'))
    cal = [p for p in P if sum((p.get('limit_days') or {}).values())]
    if cal:
        b.append(viz.fig(f"<h3>{L('Days on which a usage limit was hit, by person', 'Dani s nailaskom na ograničenje, po osobi')}</h3><div class='wrap'><table>" +
                         ''.join(f"<tr><td class='name'>{E(p['_n'])}</td><td>{audit.calendar_of(p['limit_days'], last, 26, 9)}</td><td class='r'>{nf(sum(p['limit_days'].values()))}</td></tr>" for p in cal) + '</table></div>' +
                         "<p class='note'>" + L('Last 26 weeks, one square per day, Monday on top. A pattern on the same weekday usually points to one recurring kind of work.', 'Zadnjih 26 tjedana, jedan kvadrat po danu, ponedjeljak je gore. Uzorak na isti dan u tjednu obično upućuje na jednu vrstu posla koja se ponavlja.') + '</p>', 'limit-days'))
    lv = [('long_history_cost', L('Long history', 'Duga povijest')), ('helper_smaller_model_scenario', L('Helper agents, smaller-model scenario', 'Pomoćni agenti, scenarij s manjim modelom')), ('cold_restart_cost', L('Back after a break', 'Povratak nakon pauze'))]
    mxl = max((p.get(k) or 0 for p in P for k, _ in lv), default=1) or 1
    b.append(f"<h3>{L('Where use piles up, by person', 'Gdje se korištenje gomila, po osobi')}</h3><div class='wrap'><table><tr><th>{L('Person', 'Osoba')}</th>" + ''.join(f'<th>{E(h)}</th>' for _, h in lv) + f"<th class='r'>{L('Limit hits', 'Ograničenja')}</th></tr>" +
             ''.join(f"<tr><td class='name'>{E(p['_n'])}</td>" + ''.join(f"<td>{viz.ibar(p.get(k) or 0, mxl, money(p.get(k) or 0), 'user' if k != 'long_history_cost' else '')}</td>" for k, _ in lv) + f"<td class='r'>{nf(p['limit_hits']['total'])}</td></tr>" for p in P) + '</table></div>' +
             "<p class='note'>" + L('The three overlap, so do not add them together. They show where to look, not a promised saving.', 'Ta se tri iznosa preklapaju, pa ih ne zbrajajte. Pokazuju gdje pogledati, a ne obećanu uštedu.') + '</p>')
    unp = C()
    for p in P: unp.update(p.get('unpriced_tokens') or {})
    if unp: b.append("<p class='note'>" + E(audit.unpriced_note(dict(unpriced_tokens=dict(unp.most_common())))) + '</p>')
    b.append("<p class='note' style='margin-top:40px'>" + L('Dollar figures estimate what the same use would cost at list prices; on a subscription they show volume, not what was paid. Reading-based figures come from one model pass over a shortened transcript of a sample of each person\'s sessions, mostly their costliest ones, so they are not a picture of all their work.',
                                                           'Iznosi u dolarima procjena su koliko bi isto korištenje stajalo po cjeniku; uz pretplatu pokazuju opseg, a ne plaćeni iznos. Brojke iz čitanja dolaze od jednog prolaza modela kroz skraćeni prijepis uzorka sesija svake osobe, većinom onih najskupljih, pa nisu slika cijelog njezina rada.') + "</p>")
    os.makedirs(out, exist_ok=True); f = os.path.join(out, 'team.html')
    open(f, 'w', encoding='utf-8').write(page(title, ''.join(b))); print('team.html:', f)
    if lead: print(L('THE SHORT VERSION:', 'UKRATKO:'), ' '.join(lead))
    print(L('People', 'Osoba') + f': {n}. ' + L('To do first', 'Prvo napraviti') + ': ' + ('; '.join(f"{h} ({', '.join(who)})" for _, h, _, _, who, *_ in cards[:3]) or L('nothing stands out yet', 'zasad ništa ne odskače')) + '.')


if __name__ == '__main__':
    main()
