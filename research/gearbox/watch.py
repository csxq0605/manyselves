from pathlib import Path
import json,sys
D=Path(__file__).resolve().parent
def events(d):
    for line in (d/'events.jsonl').read_text('utf8',errors='replace').splitlines():
        try:yield json.loads(line)
        except ValueError:pass
def folder(d):
    return d/'files' if (d/'done.json').exists() else Path((d/'workspace.txt').read_text('utf8'))
def trials(f):
    for p in sorted((f/'trials').glob('*.json')):
        try:yield json.loads(p.read_text())
        except ValueError:pass
if __name__=='__main__':
    for file in D.glob('*/events.jsonl'):
        d=file.parent
        rows=list(events(d))
        f=folder(d)
        items=[v['item'] for v in rows if v['type']=='item.completed']
        cmds=[i for i in items if i['type']=='command_execution']
        messages=[i['text'] for i in items if i['type']=='agent_message']
        print(d.name,rows[-1]['type'] if rows else '-',len(cmds),[p.name for p in f.glob('*.py')], [x.get('motion',{}).get('output_rpm',x.get('reason','clash' if x.get('overlaps_mm3') else 'error')) for x in trials(f)])
        if d.name in sys.argv or 'all' in sys.argv:
            if messages:print(messages[-1][:270])
            if cmds:print(cmds[-1]['aggregated_output'][-240:])
