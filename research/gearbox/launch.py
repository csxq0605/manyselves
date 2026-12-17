from pathlib import Path
import os,sys,tempfile,shutil,subprocess,json,time
D=Path(__file__).resolve().parent
py=Path(os.environ.get('CAD_PYTHON',sys.executable))
def worker(name,role,inputs=()):
    record=D/name
    record.mkdir(parents=True,exist_ok=True)
    if (record/'done.json').exists():return str(record/'files')
    root=Path(tempfile.mkdtemp(prefix='cad16_'))
    for src in inputs:shutil.copy2(src,root/src.name)
    common=fr"""
Work in the current blank Windows PowerShell workspace instead of /workspace. Only use shell and file editing here. No network, other workspaces, assistants, solutions or inspecting evaluator files. Write genuine Python CAD from scratch. Installed interpreter: & '{py}' -B .\yourfile.py . Local Python checks, API introspection and edits are allowed. Do not install anything. Avoid long sweeps. Aim to finish promptly, within about 15 shell calls excluding simulations. Use actual tools. Never replace geometry with mock results. """
    test=f"""
Produce self-contained final.py, including any collaborators' useful code inline. Only pure CAD computations and imports (build123d, math, numpy, standard math helpers) in final.py, no external files, no I/O, no patching the environment. Use the real rigid body tester on your final.py with this exact PowerShell command, no arguments:
& '{py}' -B '{D/"rig.py"}'
You have up to 5 calls including invalid builds. Use it at least once, iterate based on observations. The tool logs each version under trials, don't edit those logs. If PowerShell command times out check for a JSON log before retrying. Aim for an actual -15 rpm output. Keep your best tested file as final.py. Briefly report measurements and unresolved issues."""
    roles={'structured':'Work alone, in one session. First design and implement each stage in its own Python function returning the two real gear solids in world coordinates in transmission order. Test each pair locally before integrating both into the complete assembly and iterating.'+test,'solo':'You own the full original task.'+test,
    'first':'You own input to compound (stage one). Independently implement and locally test ONLY this pair of gears. Deliver first.py with function first() returning the two build123d solid gears in world coordinates in transmission order. Write first.txt with interface and assumptions. Another engineer will combine both pairs and run the rig. No full assembly or simulation by you.',
    'second':'You own compound to output (stage two). Independently implement and locally test ONLY this pair of gears. Deliver second.py with function second() returning the two build123d solid gears in world coordinates in transmission order. Write second.txt with interface and assumptions. Another engineer will combine both pairs and run the rig. No full assembly or simulation by you.',
    'primitive':'Your role is to independently develop a reusable bevel gear geometry generator for both stages. Design the API and geometry yourself. Write gear.py and a tested usage note gear.txt. Test an actual gear with Python. Leave gearbox assembly and simulation to a collaborator. Do not write the complete assembly.',
    'merge':'You receive two separately authored stages in first.py and second.py with notes. Combine them, address interface and physical issues, revise as needed. Report what you reused or replaced.'+test,
    'assemble':'You receive a gear generator gear.py and notes gear.txt from a geometry specialist. Design and code the actual two-stage assembly, use and adapt the generator. Report what you reused or replaced.'+test}
    prompt=(D/'instruction.md').read_text('utf8')+common+roles[role]
    if name.startswith('fixture_'):
        prompt+='\nSupplementary test-rig specification for this run only. The physical shaft radius is 2.2 mm. Actual mounting segments along the stated axes: input z in [20,30], compound x in [14,42], output y in [2,6].'
    (record/'prompt.txt').write_text(prompt,'utf8')
    (record/'workspace.txt').write_text(str(root),'utf8')
    cmd=[shutil.which('node'),str(Path(os.environ['APPDATA'])/'npm/node_modules/@openai/codex/bin/codex.js'),'exec','--skip-git-repo-check','--ephemeral','-s','workspace-write','-m','gpt-6.3-astra','-c','model_reasoning_effort="medium"','--json','-']
    start=time.time()
    with (record/'events.jsonl').open('w',encoding='utf8') as out,(record/'stderr.txt').open('w',encoding='utf8') as err:
        p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=out,stderr=err,cwd=root)
        p.communicate(prompt.encode('utf8'),timeout=1100)
    shutil.copytree(root,record/'files',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','.git'))
    status=dict(exit=p.returncode,elapsed=time.time()-start,model='gpt-6.3-astra')
    (record/'done.json').write_text(json.dumps(status))
    print(name,status,list(i.name for i in root.iterdir()),flush=True)
    if p.returncode:raise RuntimeError(name)
    return str(record/'files')
if __name__=='__main__':worker('solo','solo')
