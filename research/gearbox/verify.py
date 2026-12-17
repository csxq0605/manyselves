from pathlib import Path
import csv,json,ast,re
d=Path(__file__).parent
for p in d.glob('*.md'):
    for link in re.findall(r'\]\(([^)]+)\)',p.read_text('utf-8-sig')):
        assert link.startswith('https:') or (d/link).exists(),link
for f in d.glob('*.py'):ast.parse(f.read_text('utf-8-sig'))
attempts=list(csv.DictReader((d/'attempts.csv').open(encoding='utf-8-sig')))
rows=list(csv.DictReader((d/'results.csv').open(encoding='utf-8-sig')))
assert len(attempts)==33 and sum(a['state']=='motion' for a in attempts)==19
assert len(rows)==9 and len(list(d.glob('*/done.json')))==13
assert len(list(d.glob('*.step')))==8
for r in rows:
    print(r['route'],r['official'],r['compatible'],r['rpm'])
    assert r['official'] and r['compatible']
    if r['rpm']:assert abs(float(r['verified_rpm'])-float(r['rpm']))<1e-6
    if not r['route'].endswith('raw'):assert r['chosen']!='[]'
for p in d.glob('*/prompt.txt'):
    assert p.read_text('utf8').startswith((d/'instruction.md').read_text('utf8'))
print('Verified logs, scores, links and source prompts.')
