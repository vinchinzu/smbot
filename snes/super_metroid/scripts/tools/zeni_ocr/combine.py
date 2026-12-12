"""Align the #54_zeni and #92_zeni room lists and write per-run and combined CSVs.

Inputs (scratch JSON from the OCR pipeline): both.json {a: #54 rows}, b92.json (#92 rows).
Outputs go to docs/research/. See docs/research/zeni_room_times.md.
"""
import csv, difflib, json, sys
S, R = sys.argv[1], 'docs/research/'
A = json.load(open(S + 'both.json'))['a']; B = json.load(open(S + 'b92.json'))
for x in A:
    if x['room'].endswith(' I'): x['room'] = x['room'][:-2]
fr = lambda s: round(float(s) * 60)
sm = difflib.SequenceMatcher(None, [x['room'] for x in A], [x['room'] for x in B], autojunk=False)
rows = []
for op, i1, i2, j1, j2 in sm.get_opcodes():
    if op == 'equal': rows += [(A[i1 + k], B[j1 + k]) for k in range(i2 - i1)]
    else: rows += [(A[k], None) for k in range(i1, i2)] + [(None, B[k]) for k in range(j1, j2)]
for name, L in (('54', A), ('92', B)):
    with open(f'{R}{name}_zeni_room_times.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['seq', 'video_ts', 'room', 'rta_sec', 'note'])
        for i, x in enumerate(L): w.writerow([i + 1, x['video_ts'], x['room'], x['rta_sec'], x.get('note', '')])
with open(R + 'zeni_room_times_combined.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['seq', 'room', 's54', 'f54', 's92', 'f92', 'delta_f(92-54)', 'best_s'])
    for n, (a, b) in enumerate(rows, 1):
        sa = float(a['rta_sec']) if a else None; sb = float(b['rta_sec']) if b else None
        w.writerow([n, (a or b)['room'], sa if a else '', fr(sa) if a else '', sb if b else '', fr(sb) if b else '',
                    fr(sb) - fr(sa) if a and b else '', min(v for v in (sa, sb) if v is not None)])
print(len(A), len(B), len(rows), [(a and a['room'], b and b['room']) for a, b in rows if not (a and b)])
