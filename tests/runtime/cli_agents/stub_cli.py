"""A stand-in for a coding-agent CLI, driven by directives in its prompt.

Directives, one per prompt line:
  @write <path> <text>      write text (\\n escapes allowed) to a file
  @append <path> <text>     append text to a file
  @run <command line>       run a command, append its output to tool.log
  @usage <input> <output>   report this token usage
  @sleep <seconds>          wait
  @exit <code>              exit with this code after emitting events
  @first <path> <text>      write only on a first attempt (no .attempted marker yet)
  @later <path> <text>      write only on a repair attempt (.attempted marker present)
Other lines are ignored, as a real agent would read them as instructions.
Prints Codex ``exec --json`` events, or Claude ``stream-json`` with --claude.
Each start appends one line to the file named by $STUB_COUNTER, if set.
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path


def emit(event):
    print(json.dumps(event), flush=True)


def main():
    claude = "--claude" in sys.argv
    prompt = sys.stdin.read()
    counter = os.environ.get("STUB_COUNTER")
    if counter:
        with open(counter, "a", encoding="utf-8") as handle:
            handle.write(os.environ.get("MANYSELVES_STEP", "?") + "\n")
    usage = (1000, 100)
    code = 0
    if not claude:
        emit({"type": "thread.started", "thread_id": "stub"})
        emit({"type": "turn.started"})
    for line in prompt.splitlines():
        if not line.startswith("@"):
            continue
        op, _, rest = line.partition(" ")
        if op in ("@first", "@later"):
            if Path(".attempted").exists() != (op == "@later"):
                continue
            op = "@write"
        if op in ("@write", "@append"):
            path, _, text = rest.partition(" ")
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a" if op == "@append" else "w", encoding="utf-8") as handle:
                handle.write(text.replace("\\n", "\n"))
            emit({"type": "item.completed", "item": {"type": "file_change", "path": path}})
        elif op == "@run":
            proc = subprocess.run(shlex.split(rest), capture_output=True, text=True)
            with open("tool.log", "a", encoding="utf-8") as handle:
                handle.write(f"$ {rest}\nrc={proc.returncode}\n{proc.stdout}{proc.stderr}\n")
            emit({"type": "item.completed", "item": {"type": "command_execution", "command": rest, "exit_code": proc.returncode}})
        elif op == "@usage":
            a, b = rest.split()
            usage = (int(a), int(b))
        elif op == "@sleep":
            time.sleep(float(rest))
        elif op == "@exit":
            code = int(rest)
    if "@first" in prompt or "@later" in prompt:
        Path(".attempted").write_text("1")
    if claude:
        emit({"type": "result", "subtype": "success", "num_turns": 3, "total_cost_usd": 0.01,
              "usage": {"input_tokens": usage[0] // 10, "cache_read_input_tokens": usage[0] - usage[0] // 10,
                        "cache_creation_input_tokens": 0, "output_tokens": usage[1]}})
    else:
        emit({"type": "turn.completed", "usage": {"input_tokens": usage[0], "cached_input_tokens": usage[0] // 2, "output_tokens": usage[1]}})
    return code


if __name__ == "__main__":
    raise SystemExit(main())
