"""Assess completed sessions. Keep primary submission untouched."""
from grade import *
def process(prefix):
    plan=[prefix+n for n in (['solo','merge','assemble'] if prefix else ['solo','structured','merge','assemble'])]
    limit=time.monotonic()+2400
    while plan and time.monotonic()<limit:
        for name in list(plan):
            f=D/name
            if (f/'done.json').exists():
                plan.remove(name)
                try:grade(name)
                except Exception as ex:print(name,repr(ex),flush=True)
        if plan:time.sleep(8)
if __name__=='__main__':process(sys.argv[1] if len(sys.argv)>1 else '')
