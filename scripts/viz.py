#!/usr/bin/env python3
"""Page style and the small charts both reports are drawn with. Plain HTML and inline SVG, no outside files,
so a report opens anywhere and can be mailed as one file. Nothing here knows the report language: callers pass labels."""
import html

E = lambda x: html.escape(str(x))

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#191919;--mut:#666;--line:#e4e1d8;--grid:#e7e7e7;--bar:#257de0;--soft:#e3eefb;--good:#0aac23;--goodink:#006c10;--warn:#fbb315;--warnink:#8a5a00;--bad:#dc3c3d;
--o1:#257de0;--o2:#00b894;--o3:#f2a600;--o4:#dc3c3d;--o5:#b9b9b9;--off:#dcdad3;--user:#f47230;
--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;--s5:#ee7fac;--s6:#008a17;--s7:#6a4ce2;--s8:#ec4647;--s9:#9a9a9a;--heat:37,125,224}
@media(prefers-color-scheme:dark){:root{--bg:#0f0f0e;--card:#191919;--ink:#efefef;--mut:#9c9c9c;--line:#303030;--grid:#303030;--bar:#338ced;--soft:#15283d;--good:#0aac23;--goodink:#53c556;--warn:#fbb315;--warnink:#fbb315;--bad:#eb6263;
--o1:#338ced;--o2:#00a888;--o3:#d28e05;--o4:#e24d8b;--o5:#5a5a5a;--off:#333;--user:#e76624;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;--s5:#e24d8b;--s6:#0aac23;--s7:#9887ef;--s8:#eb6263;--s9:#6f6f6f;--heat:51,140,237}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif}
main{max-width:980px;margin:0 auto;padding:36px 20px 90px}h1{font-size:30px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:22px;margin:56px 0 6px;letter-spacing:-.01em}h3{font-size:16px;margin:26px 0 8px}
.sub{color:var(--mut);margin:0 0 20px}.h2sub{color:var(--mut);margin:0 0 16px;font-size:15px}
.lead{font-size:20px;line-height:1.45;margin:18px 0 22px;font-weight:500}
.priv{background:var(--soft);border-radius:8px;padding:10px 14px;font-size:14px;margin:0 0 8px}
.note{color:var(--mut);font-size:14px}.pill{font-size:12px;border:1px solid var(--line);border-radius:20px;padding:1px 8px;color:var(--mut);white-space:nowrap}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:0 0 12px}.card h3{margin:0 0 6px;font-size:18px}.card p{margin:4px 0}
.do{background:var(--soft);border-radius:8px;padding:10px 12px;margin-top:10px!important}.do b{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut);display:block;margin-bottom:2px}
.chk{color:var(--mut);font-size:14px}
/* score cards */
.score{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:0 0 10px}
.m{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:6px;border-top:4px solid var(--line)}
.m.good{border-top-color:var(--good)}.m.warn{border-top-color:var(--warn)}
.m .big{font-size:34px;font-weight:700;line-height:1.1;letter-spacing:-.02em;font-variant-numeric:tabular-nums}.m .big small{font-size:16px;font-weight:500;color:var(--mut);letter-spacing:0}
.m .lab{font-size:14px;color:var(--mut);flex:1}.m .st{font-size:12px;font-weight:600}.m.good .st{color:var(--goodink)}.m.warn .st{color:var(--warnink)}
/* pattern cards */
.pat{display:grid;grid-template-columns:150px 1fr;gap:20px;align-items:start}.pat .ev{text-align:center}.pat .ev .n{font-size:30px;font-weight:700;line-height:1;font-variant-numeric:tabular-nums}
.pat .ev .n small{font-size:14px;color:var(--mut);font-weight:500}.pat .ev .dots{justify-content:center;margin-top:8px}.pat .ev .cap{font-size:12px;color:var(--mut);margin-top:6px}
.num{display:inline-block;width:26px;height:26px;border-radius:50%;background:var(--ink);color:var(--card);text-align:center;font-weight:600;margin-right:8px;line-height:26px;font-size:14px}
@media(max-width:620px){.pat{grid-template-columns:1fr}.pat .ev{text-align:left}.pat .ev .dots{justify-content:flex-start}}
/* lever cards */
.lev{display:grid;grid-template-columns:1fr max-content;gap:18px;align-items:start}.lev .amt{font-size:28px;font-weight:700;text-align:right;line-height:1.1;font-variant-numeric:tabular-nums}.lev .amt small{display:block;font-size:12px;font-weight:500;color:var(--mut)}
@media(max-width:620px){.lev{grid-template-columns:1fr}.lev .amt{text-align:left}}
/* dots */
.dots{display:flex;flex-wrap:wrap;gap:4px}.dots i{width:11px;height:11px;border-radius:50%;background:var(--off)}.dots i.on{background:var(--bar)}
.dots i.o1,.sw.o1,.seg.o1{background:var(--o1)}.dots i.o2,.sw.o2,.seg.o2{background:var(--o2)}.dots i.o3,.sw.o3,.seg.o3{background:var(--o3)}.dots i.o4,.sw.o4,.seg.o4{background:var(--o4)}.dots i.o5,.sw.o5,.seg.o5{background:var(--o5)}
/* bars */
.bars{display:grid;grid-template-columns:minmax(120px,36%) 1fr max-content;gap:7px 12px;align-items:center}
.bars i{display:block;height:16px;border-radius:0 4px 4px 0;background:var(--bar);min-width:2px}.bars i.user{background:var(--user)}.bars i.mut{background:var(--o5)}
.bars .v{font-variant-numeric:tabular-nums;color:var(--mut);font-size:14px}
@media(max-width:560px){.bars{grid-template-columns:1fr max-content}.bars .l{grid-column:1/-1;margin-top:6px}}
/* stacked bar */
.stack{display:flex;gap:2px;height:30px;border-radius:6px;overflow:hidden;background:var(--card)}.stack.thin{height:16px;border-radius:4px}
.seg{min-width:2px;color:#fff;font-size:12px;font-weight:600;line-height:30px;padding:0 6px;overflow:hidden;white-space:nowrap;text-overflow:clip}.seg.dark{color:#0b0b0b}.stack.thin .seg{padding:0;font-size:0}
.s1{background:var(--s1)}.s2{background:var(--s2)}.s3{background:var(--s3)}.s4{background:var(--s4)}.s5{background:var(--s5)}.s6{background:var(--s6)}.s7{background:var(--s7)}.s8{background:var(--s8)}.s9{background:var(--s9)}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:13px;color:var(--mut);margin:8px 0 0}.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:baseline}
.two{display:grid;grid-template-columns:1fr 1fr;gap:24px}@media(max-width:700px){.two{grid-template-columns:1fr}}
/* tables */
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:8px 8px;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--mut);font-weight:500;font-size:13px;vertical-align:bottom}td.r,th.r{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.wrap{overflow-x:auto}
td.name{font-weight:600;white-space:nowrap}td .ib{display:inline-block;height:12px;border-radius:0 3px 3px 0;background:var(--bar);vertical-align:middle;margin-right:6px;min-width:2px}
td.heat{text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap;border-left:2px solid var(--card);border-bottom:2px solid var(--card)}td.heat.flag{font-weight:700;box-shadow:inset 0 0 0 2px var(--ink)}
th.c{text-align:center;max-width:110px}
svg{display:block;width:100%;height:auto}svg text{font:12px -apple-system,Segoe UI,Helvetica,Arial,sans-serif;fill:var(--mut)}svg .tl{fill:#fff;font-weight:600}svg .tld{fill:#0b0b0b;font-weight:600}
li{margin:3px 0}.ok{list-style:none;padding:0}.ok li{padding-left:28px;position:relative;margin:8px 0}.ok li::before{content:"✓";position:absolute;left:0;top:0;width:20px;height:20px;border-radius:50%;background:var(--good);color:#fff;font-size:13px;text-align:center;line-height:20px;font-weight:700}
pre{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;white-space:pre-wrap;font:13px/1.6 ui-monospace,Menlo,Consolas,monospace;margin:8px 0}
.copy{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:6px;padding:4px 12px;cursor:pointer}
details{margin:12px 0}summary{cursor:pointer;font-weight:600}
.fig{position:relative}.fig>h2,.fig>h3{padding-right:56px}.png{position:absolute;right:0;top:0;font:inherit;font-size:11px;border:1px solid var(--line);background:var(--card);color:var(--mut);border-radius:6px;padding:1px 7px;cursor:pointer;opacity:.6}.png:hover{opacity:1}.fig.nh>.png{top:-24px}
td.dg{white-space:nowrap;border-left:2px solid var(--card);border-bottom:2px solid var(--card);font-variant-numeric:tabular-nums}td.dg b{font-size:16px}td.dg small{display:block;color:var(--mut);font-size:12px}
td.dg.better{background:rgba(10,172,35,.16)}td.dg.worse{background:rgba(220,60,61,.16)}
.tag{display:inline-block;font-size:12px;font-weight:600;border-radius:20px;padding:1px 9px;margin-right:4px;white-space:nowrap}.tag.better{background:rgba(10,172,35,.16);color:var(--goodink)}.tag.worse{background:rgba(220,60,61,.16);color:var(--bad)}.tag.same{color:var(--mut);font-weight:400;padding-left:0}
.ln{transition:opacity .12s}.hl .ln{opacity:.1}.hl .ln.on{opacity:1}.hl tr[data-p]{opacity:.4}.hl tr[data-p].on{opacity:1}
.tabs{margin:0 0 10px}.tabs .copy{margin-right:6px}.tabs .copy.cur{background:var(--ink);color:var(--card);border-color:var(--ink)}
.dl{font-weight:600;white-space:nowrap}.dl.better{color:var(--goodink)}.dl.worse{color:var(--bad)}.dl.same{color:var(--mut);font-weight:400}
@media print{details{display:block}.copy,.png{display:none}}
"""

PNG_JS = """function png(b){var f=b.parentNode,r=f.getBoundingClientRect(),p=16,w=Math.ceil(r.width)+2*p,h=Math.ceil(r.height)+2*p,c=f.cloneNode(true);
c.querySelectorAll('.png,.copy').forEach(function(x){x.remove()});c.style.margin='0';
var cs=getComputedStyle(document.body),css=document.querySelector('style').textContent.split('&').join('&amp;').split('<').join('&lt;');
var svg="<svg xmlns='http://www.w3.org/2000/svg' width='"+w+"' height='"+h+"' viewBox='0 0 "+w+" "+h+"'><foreignObject x='0' y='0' width='"+w+"' height='"+h+"'><div xmlns='http://www.w3.org/1999/xhtml' style='box-sizing:border-box;width:"+w+"px;height:"+h+"px;padding:"+p+"px;background:"+cs.backgroundColor+";color:"+cs.color+";font:16px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif'><style>"+css+" h2,h3{margin-top:0}</style>"+new XMLSerializer().serializeToString(c)+"</div></foreignObject></svg>";
var im=new Image();im.onload=function(){try{var k=2,cv=document.createElement('canvas');cv.width=w*k;cv.height=h*k;var x=cv.getContext('2d');x.scale(k,k);x.drawImage(im,0,0,w,h);var a=document.createElement('a');a.download=(f.getAttribute('data-name')||'chart')+'.png';a.href=cv.toDataURL('image/png');document.body.appendChild(a);a.click();a.remove();window.__png=a.href.length}catch(e){window.__png='error: '+e;alert(b.getAttribute('data-fail'))}};
im.onerror=function(){window.__png='error: image';alert(b.getAttribute('data-fail'))};im.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)}"""

HL_JS = """document.addEventListener('mouseover',function(e){var t=e.target.closest?e.target.closest('[data-p]'):null;document.querySelectorAll('.on').forEach(function(x){x.classList.remove('on')});
if(t){document.body.classList.add('hl');document.querySelectorAll('[data-p="'+t.getAttribute('data-p')+'"]').forEach(function(x){x.classList.add('on')})}else document.body.classList.remove('hl')});
function sw(b,id){var f=b.closest('.fig');f.querySelectorAll('.pane').forEach(function(x){x.style.display=x.id==id?'':'none'});f.querySelectorAll('.tabs .copy').forEach(function(x){x.classList.toggle('cur',x==b)})}"""

JS = PNG_JS + HL_JS + "function cp(b){var t=b.parentNode.querySelector('pre').innerText;navigator.clipboard&&navigator.clipboard.writeText(t).then(function(){var o=b.textContent;b.textContent='✓';setTimeout(function(){b.textContent=o},1200)})}"


def page(title, body, lang):
    return (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{E(title)}</title>'
            f'<style>{CSS}</style></head><body><main>{body}</main><script>{JS}</script></body></html>')


PNG_FAIL = 'This browser could not save the picture. Take a screenshot instead.'

def fig(inner, name='chart', head=True):
    """Wraps a chart (with its heading, when head) so it gets a button that saves it as a PNG picture."""
    if not inner: return ''
    return f"<div class='fig{'' if head else ' nh'}' data-name='{E(name)}'><button class='png' onclick='png(this)' data-fail='{E(PNG_FAIL)}'>PNG</button>{inner}</div>"


def calendar(days, end, weeks=26, month=lambda d: d[5:7], wd=('M', '', 'W', '', 'F', '', ''), unit='', cell=13):
    """days: {iso date: count}. One square per day, weeks as columns (Monday on top), the last column is the week of end."""
    import datetime as dt
    e = dt.date.fromisoformat(end); start = e - dt.timedelta(days=e.weekday() + 7 * (weeks - 1)); L, T, s = 20, 16, cell + 2; g = []; last = None
    for i, t in enumerate(wd):
        if t: g.append(f"<text x='0' y='{T + i * s + cell - 2}'>{E(t)}</text>")
    for w in range(weeks):
        mon = start + dt.timedelta(days=7 * w)
        if mon.month != last:
            last = mon.month
            if w < weeks - 1: g.append(f"<text x='{L + w * s}' y='{T - 5}'>{E(month(mon.isoformat()))}</text>")
        for d in range(7):
            day = mon + dt.timedelta(days=d)
            if day > e: continue
            n = days.get(day.isoformat(), 0)
            fill = "fill='var(--off)'" if not n else f"fill='var(--bad)' fill-opacity='{1 if n >= 3 else 0.7 if n == 2 else 0.45}'"
            g.append(f"<rect x='{L + w * s}' y='{T + d * s}' width='{cell}' height='{cell}' rx='3' {fill}><title>{day.isoformat()}: {n} {E(unit)}</title></rect>")
    W = L + weeks * s; H = T + 7 * s
    return f"<svg viewBox='0 0 {W} {H}' role='img' style='width:{W}px;max-width:100%'>{''.join(g)}</svg>"


def metric(big, label, status='', status_text='', extra='', small=''):
    """One number a reader should take in at a glance. status: 'good', 'warn' or ''."""
    return (f"<div class='m {status}'><div class='big'>{E(big)}{f' <small>{E(small)}</small>' if small else ''}</div><div class='lab'>{E(label)}</div>{extra}"
            + (f"<div class='st'>{E(status_text)}</div>" if status_text else '') + '</div>')


def dots(parts, total=None):
    """parts: [(css class, count)]. A row of dots, one per session; the rest up to total are empty."""
    n = sum(c for _, c in parts); total = max(total or n, n)
    if total > 120: return ''
    return "<div class='dots'>" + ''.join(f"<i class='{k}'></i>" * c for k, c in parts) + '<i></i>' * (total - n) + '</div>'


def bars(rows, fmt=str):
    """rows: (label, value) or (label, value, css class). Horizontal bars with the value at the end."""
    mx = max((r[1] for r in rows), default=1) or 1
    return "<div class='bars'>" + ''.join(f"<span class='l'>{E(r[0])}</span><i class='{r[2] if len(r) > 2 else ''}' style='width:{100 * r[1] / mx:.1f}%'></i><span class='v'>{fmt(r[1])}</span>" for r in rows) + '</div>'


DARK_TEXT = {'o3', 'o5', 's4'}

def stack(parts, fmt=str, scale=None, thin=False, legend=True):
    """parts: [(label, value, css class)]. One bar split by share; labels inside where they fit, legend below."""
    parts = [p for p in parts if p[1] > 0]; tot = sum(p[1] for p in parts) or 1; full = scale or tot
    h = f"<div class='stack{' thin' if thin else ''}' style='width:{100 * tot / full:.1f}%'>" + ''.join(
        f"<div class='seg {c}{' dark' if c in DARK_TEXT else ''}' style='flex:{v / tot:.4f}' title='{E(l)}: {E(fmt(v))}'>{E(fmt(v)) if v / full > 0.09 and not thin else ''}</div>" for l, v, c in parts) + '</div>'
    if legend: h += "<div class='legend'>" + ''.join(f"<span><i class='sw {c}'></i>{E(l)} {E(fmt(v))}</span>" for l, v, c in parts) + '</div>'
    return h


def legend(items):
    return "<div class='legend'>" + ''.join(f"<span><i class='sw {c}'></i>{E(l)}</span>" for l, c in items) + '</div>'


def _squarify(vals, x, y, w, h):
    """Rectangles (x, y, w, h) with areas in proportion to vals (largest first), kept as square as they will go."""
    tot = float(sum(vals)) or 1.0; areas = [v * w * h / tot for v in vals]; out = []; row = []
    def worst(r, side):
        s = sum(r); return max(max(side * side * a / (s * s), s * s / (side * side * a)) for a in r if a > 0) if s else 1e9
    def lay(r):
        nonlocal x, y, w, h
        s = sum(r)
        if w >= h:
            cw = s / h if h else 0; yy = y
            for a in r: out.append((x, yy, cw, a / cw if cw else 0)); yy += a / cw if cw else 0
            x += cw; w -= cw
        else:
            ch = s / w if w else 0; xx = x
            for a in r: out.append((xx, y, a / ch if ch else 0, ch)); xx += a / ch if ch else 0
            y += ch; h -= ch
    for a in areas:
        side = min(w, h)
        if row and worst(row + [a], side) > worst(row, side): lay(row); row = []
        row.append(a)
    if row: lay(row)
    return out


def treemap(items, W=940, H=380):
    """items: [(label, value, value text, css fill var, tooltip)], largest first. Area = value."""
    items = [i for i in items if i[1] > 0]
    if not items: return ''
    rects = _squarify([i[1] for i in items], 0, 0, W, H); g = []
    for (label, v, vt, fill, tip), (x, y, w, h) in zip(items, rects):
        cls = 'tld' if fill in ('--o3', '--o5', '--off') else 'tl'
        t = ''
        if w > 64 and h > 40:
            n = int((w - 14) / 6.4); lab = label if len(label) <= n else label[:max(1, n - 1)].rstrip() + '…'
            t = f"<text class='{cls}' x='{x + 8:.1f}' y='{y + 19:.1f}'>{E(lab)}</text><text class='{cls}' x='{x + 8:.1f}' y='{y + 36:.1f}' style='font-weight:400'>{E(vt)}</text>"
        elif w > 46 and h > 20:
            t = f"<text class='{cls}' x='{x + 6:.1f}' y='{y + 15:.1f}' style='font-weight:400'>{E(vt)}</text>"
        g.append(f"<g><title>{E(tip)}</title><rect x='{x + 1:.1f}' y='{y + 1:.1f}' width='{max(0, w - 2):.1f}' height='{max(0, h - 2):.1f}' rx='4' fill='var({fill})'/>{t}</g>")
    return f"<svg viewBox='0 0 {W} {H}' role='img'>{''.join(g)}</svg>"


def weekbars(weeks, fmt=str, marks=None, mark_label='', month=lambda d: d[5:7], series=None, W=940, H=210):
    """weeks: [(iso date of the Monday, value)] or, with series=[css classes], [(date, [values per series])].
    marks: {iso date of the Monday: count}, drawn above that week's bar."""
    if not weeks: return ''
    tot = lambda v: sum(v) if isinstance(v, (list, tuple)) else v
    mx = max(tot(v) for _, v in weeks) or 1; n = len(weeks); L, R, T, B = 6, 6, 30, 24
    bw = (W - L - R) / n; ph = H - T - B; g = []
    g.append(f"<line x1='{L}' x2='{W - R}' y1='{T + ph}' y2='{T + ph}' stroke='var(--grid)'/><line x1='{L}' x2='{W - R}' y1='{T}' y2='{T}' stroke='var(--grid)' stroke-dasharray='2 4'/><text x='{L}' y='{T - 6}'>{E(fmt(mx))}</text>")
    last = None
    for i, (d, v) in enumerate(weeks):
        x = L + i * bw; vals = v if isinstance(v, (list, tuple)) else [v]; y = T + ph
        tip = f"{d}: {fmt(tot(v))}" + (f" · {mark_label}: {marks[d]}" if marks and marks.get(d) else '')
        seg = ''
        for j, a in enumerate(vals):
            hh = ph * a / mx
            if a <= 0: continue
            hh = max(hh, 1); y -= hh; seg += f"<rect x='{x + 1:.1f}' y='{y:.1f}' width='{max(1, bw - 2):.1f}' height='{max(1, hh - (1 if len(vals) > 1 and hh > 3 else 0)):.1f}' rx='2' fill='var(--{(series[j] if series else 'bar')})'/>"
        if marks and marks.get(d):
            seg += f"<circle cx='{x + bw / 2:.1f}' cy='{max(T - 14, y - 10):.1f}' r='6' fill='var(--bad)'/><text x='{x + bw / 2:.1f}' y='{max(T - 14, y - 10) + 3.5:.1f}' text-anchor='middle' style='fill:#fff;font-size:9px;font-weight:700'>{marks[d]}</text>"
        g.append(f"<g><title>{E(tip)}</title><rect x='{x:.1f}' y='{T}' width='{bw:.1f}' height='{ph}' fill='transparent'/>{seg}</g>")
        m = d[:7]
        if m != last:
            last = m
            if x < W - 30: g.append(f"<text x='{x + 1:.1f}' y='{H - 6}'>{E(month(d))}</text>")
    return f"<svg viewBox='0 0 {W} {H}' role='img'>{''.join(g)}</svg>"


def spark(vals, W=110, H=22):
    if not vals or not max(vals): return ''
    mx = max(vals); bw = W / len(vals)
    return f"<svg viewBox='0 0 {W} {H}' style='width:{W}px;height:{H}px;display:inline-block'>" + ''.join(
        f"<rect x='{i * bw:.1f}' y='{H - max(1, H * v / mx):.1f}' width='{max(1, bw - 1):.1f}' height='{max(1, H * v / mx):.1f}' fill='var(--bar)'/>" for i, v in enumerate(vals)) + '</svg>'


def monthbars(vals, tips, hi=None, fade=(), labels=None, W=230, H=64):
    """One bar per month. vals may hold None (no data: a short tick). hi: index of the bar to show in full colour;
    fade: indexes drawn pale (months that are not complete). labels: (first, last) texts under the axis."""
    nums = [v for v in vals if v is not None]
    if not nums: return ''
    mx = max(nums) or 1; n = len(vals); B = 14 if labels else 0; ph = H - B - 2; bw = W / n; g = []
    for i, v in enumerate(vals):
        x = i * bw
        if v is None: g.append(f"<g><title>{E(tips[i])}</title><rect x='{x + bw * 0.35:.1f}' y='{ph}' width='{bw * 0.3:.1f}' height='2' fill='var(--off)'/></g>"); continue
        h = max(2, ph * v / mx); op = 1 if i == hi else 0.2 if i in fade else 0.45
        g.append(f"<g><title>{E(tips[i])}</title><rect x='{x:.1f}' y='0' width='{bw:.1f}' height='{H}' fill='transparent'/><rect x='{x + 1:.1f}' y='{ph + 2 - h:.1f}' width='{max(1, bw - 2):.1f}' height='{h:.1f}' rx='2' fill='var(--bar)' fill-opacity='{op}'/></g>")
    if labels: g.append(f"<text x='0' y='{H - 2}' style='font-size:10px'>{E(labels[0])}</text><text x='{W}' y='{H - 2}' text-anchor='end' style='font-size:10px'>{E(labels[1])}</text>")
    return f"<svg viewBox='0 0 {W} {H}' role='img' style='width:100%;max-width:{W}px'>{''.join(g)}</svg>"


def lines(series, xlabels, fmt=str, pale_last=False, summary=None, W=470, H=210):
    """One line per series over the same x positions, on one scale from zero. series: [(name, css colour variable or None,
    [value or None per x], key)]. A gap in the values breaks the line. With summary=(label, values) the series are drawn
    pale and the summary line is drawn dark over them: for when there are too many series to tell apart.
    Elements of one series carry data-p=key, so hovering a name anywhere on the page can highlight it."""
    allv = [v for s in series for v in s[2] if v is not None] + ([v for v in summary[1] if v is not None] if summary else [])
    if not allv: return ''
    mx = max(allv) or 1; n = len(xlabels); L, R, T, Bm = 8, 118, 22, 22; pw = W - L - R; ph = H - T - Bm
    X = lambda i: L + (pw * i / (n - 1) if n > 1 else pw / 2); Y = lambda v: T + ph * (1 - v / mx); g = []
    if pale_last and n > 1: g.append(f"<rect x='{X(n - 1) - pw / (n - 1) / 2:.1f}' y='{T}' width='{pw / (n - 1) / 2 + 4:.1f}' height='{ph}' fill='var(--off)' fill-opacity='.45'/>")
    g.append(f"<line x1='{L}' x2='{L + pw}' y1='{T + ph}' y2='{T + ph}' stroke='var(--grid)'/><line x1='{L}' x2='{L + pw}' y1='{T}' y2='{T}' stroke='var(--grid)' stroke-dasharray='2 4'/><line x1='{L}' x2='{L + pw}' y1='{T + ph / 2}' y2='{T + ph / 2}' stroke='var(--grid)' stroke-dasharray='2 4'/><text x='{L}' y='{T - 6}'>{E(fmt(mx))}</text>")
    step = 1 if n <= 10 else 2
    for i, t in enumerate(xlabels):
        if i % step == 0 or i == n - 1: g.append(f"<text x='{X(i):.1f}' y='{H - 6}' text-anchor='{'start' if i == 0 else 'middle'}' style='font-size:10px'>{E(t)}</text>")
    def draw(name, col, vals, key, width, op, dots=True):
        d = ''; pen = False; out = ''
        for i, v in enumerate(vals):
            if v is None: pen = False; continue
            d += f"{'L' if pen else 'M'}{X(i):.1f} {Y(v):.1f}"; pen = True
        out += f"<path d='{d}' fill='none' stroke='{col}' stroke-width='{width}' stroke-linejoin='round' stroke-linecap='round' stroke-opacity='{op}'/>"
        if dots:
            for i, v in enumerate(vals):
                if v is not None: out += f"<g><title>{E(name)} · {E(xlabels[i])}: {E(fmt(v))}</title><circle cx='{X(i):.1f}' cy='{Y(v):.1f}' r='9' fill='transparent'/><circle cx='{X(i):.1f}' cy='{Y(v):.1f}' r='{width + 0.6}' fill='{col}' fill-opacity='{op}' stroke='var(--bg)' stroke-width='1'/></g>"
        return f"<g class='ln'{'' if key is None else f' data-p=\'{E(key)}\''}>{out}"
    ends = []
    for name, col, vals, key in series:
        last = next(((i, v) for i, v in reversed(list(enumerate(vals))) if v is not None), None)
        if not last: continue
        c = 'var(--s9)' if summary else f'var(--{col})'
        ends.append([Y(last[1]), name, c, key, draw(name, c, vals, key, 1.2 if summary else 2, 0.5 if summary else 1), last[1]])
    ends.sort(key=lambda e: e[0])
    if not summary:                                        # names at the line ends, nudged apart so they do not overlap
        for i in range(1, len(ends)): ends[i][0] = max(ends[i][0], ends[i - 1][0] + 13)
        over = (ends[-1][0] - (T + ph + 4)) if ends else 0
        if over > 0:
            for e in ends: e[0] -= over
            for i in range(len(ends) - 2, -1, -1): ends[i][0] = min(ends[i][0], ends[i + 1][0] - 13)
    for y, name, c, key, body, v in ends:
        lab = '' if summary else f"<text x='{L + pw + 10}' y='{y + 4:.1f}' style='fill:var(--ink)'><tspan style='fill:{c}'>●</tspan> {E(name if len(name) <= 15 else name[:14] + '…')}</text>"
        g.append(body + lab + '</g>')
    if summary:
        c = 'var(--ink)'; last = next((v for v in reversed(summary[1]) if v is not None), None)
        g.append(draw(summary[0], c, summary[1], None, 2.6, 1).replace("class='ln'", "class='md'") + (f"<text x='{L + pw + 10}' y='{Y(last) + 4:.1f}' style='fill:var(--ink);font-weight:600'>{E(summary[0])}</text>" if last is not None else '') + '</g>')
    return f"<svg viewBox='0 0 {W} {H}' role='img'>{''.join(g)}</svg>"


def heat_cell(share, text, flag=False, cap=0.6):
    """A table cell shaded by share (0 to 1); None is an empty cell."""
    if share is None: return "<td class='heat' style='color:var(--mut)'>·</td>"
    a = min(1.0, share / cap) * 0.85
    return f"<td class='heat{' flag' if flag else ''}' style='background:rgba(var(--heat),{a:.2f});{'color:#fff' if a > 0.5 else ''}'>{E(text)}</td>"


def ibar(v, mx, text, cls=''):
    """A small bar inside a table cell, followed by the number."""
    return f"<i class='ib {cls}' style='width:{70 * v / mx if mx else 0:.0f}px'></i>{E(text)}"
