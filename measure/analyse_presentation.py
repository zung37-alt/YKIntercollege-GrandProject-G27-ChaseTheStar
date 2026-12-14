"""Reproduce every presentation-day (S0, 8-9 Dec 2026) number in Section 6 and 7.
Input: the two name-free exports in data/ (answers and events). Run: python analyse_presentation.py"""
import csv, json, statistics as st, sys
from collections import Counter
A = list(csv.DictReader(open(sys.argv[1] if len(sys.argv) > 1 else 'S0_presentation_answers_20261208-09.csv', encoding='utf-8')))
E = [dict(r, p=json.loads(r['payload']), t=float(r['epoch']), i=int(r['event_id']))
     for r in csv.DictReader(open(sys.argv[2] if len(sys.argv) > 2 else 'S0_presentation_events_20261208-09.csv', encoding='utf-8'))]
day = lambda r: r['time_kst'][:10]
print('== Use')
for d in sorted({day(e) for e in E}):
    ev = [e for e in E if day(e) == d]
    print(f'  {d}: server log {ev[0]["time_kst"][11:19]}-{ev[-1]["time_kst"][11:19]}, {(ev[-1]["t"]-ev[0]["t"])/60:.0f} min')
print('  server log total min', round(sum((max(e['t'] for e in E if day(e)==d)-min(e['t'] for e in E if day(e)==d))/60 for d in {day(e) for e in E})))
print('  registrations', sum(e['type'] == 'join' for e in E), '| visitors who answered', len({a['profile'] for a in A}), '| answers', len(A), Counter(a['station'] for a in A))
print('  median answering time (ms1) s', st.median(int(a['ms1']) for a in A) / 1000)
print('== First-try correct (result F)')
for s in ('ST1', 'ST2'):
    aa = [a for a in A if a['station'] == s]; print(f'  {s}: {sum(a["result"]=="F" for a in aa)} of {len(aa)}')
st_ev = [e for e in E if e['source'] in ('ST1', 'ST2')]
tags = [e for e in st_ev if e['type'] == 'tag']
print('== Station taps', Counter(e['p']['status'] for e in tags))
out, over = Counter(), {'F': [], 'retry': []}
for e in tags:
    if e['p']['status'] != 'quiz': continue
    nxt = next((f for f in st_ev if f['i'] > e['i'] and f['source'] == e['source'] and f['type'] in ('answer', 'timeout', 'tag', 'answer_dup')), None)
    k = nxt['type'] if nxt and nxt['type'] in ('answer', 'timeout') else 'no record'
    out[k] += 1
    if k == 'answer':
        a = next(a for a in A if a['profile'] == e['p']['profile'] and a['station'] == e['source'])
        if a['offline'] == '0':
            over['F' if a['result'] == 'F' else 'retry'].append(nxt['t'] - e['t'] - (int(a['ms1']) + int(a['ms2'])) / 1000)
offline = [a for a in A if a['offline'] == '1']
print('== Quizzes started online', sum(out.values()), dict(out), '| started offline for a registered visit', sum(1 for a in offline if not any(e['p'].get('profile') == a['profile'] and e['source'] == a['station'] for e in tags)))
for k, v in over.items():
    v = sorted(v); print(f'  tap-to-stored-answer minus answering time, {k}: n={len(v)} median {st.median(v):.1f} s, range {v[0]:.1f}-{v[-1]:.1f} s')
print('== Answers taken while the station could not reach the server')
for a in offline:
    recv = next(e for e in st_ev if e['type'] == 'answer' and e['source'] == a['station'] and e['p'].get('profile') == a['profile'])
    tag_seen = any(e['p'].get('profile') == a['profile'] and e['source'] == a['station'] for e in tags)
    print(f'  {a["station"]} answered {a["time_kst"][5:19]} stored at server {recv["time_kst"][11:19]} (+{recv["t"]-float(a["epoch"]):.0f} s); server had the tap: {tag_seen}')
print('  repeat deliveries rejected', sum(e['type'] == 'answer_dup' for e in st_ev), '| offline answers rejected as unknown card', sum(e['type'] == 'answer_unknown_card' for e in st_ev))
print('== Desk and exit', Counter((e['source'], e['type']) for e in E if e['type'] in ('tag', 'tag_ignored', 'busy', 'connected', 'cert')))
print('  reader (re)connections', [e['time_kst'][5:19] for e in E if e['type'] == 'connected'])
