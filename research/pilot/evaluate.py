"""Replay public HDL candidates from the pinned EngDesign release with Icarus 12."""

import argparse
import ast
import csv
import itertools
import json
import re
import subprocess
import tempfile
from pathlib import Path

from benches import gray, smoke

ENG = "c8ec338cc5f846d792d93728b00c9448111139e5"
STALE = "f7bc831e4eff08b9652acd893553824636ae3985"


def verify(path, sha):
    git = ["git", "-C", str(path)]
    if subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != sha:
        raise ValueError(f"expected {sha}")
    subprocess.run([*git, "diff", "--quiet", "HEAD"], check=True)


def candidate(text):
    if not text.strip():
        return "", None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        node = ast.parse(text, mode="eval").body
        fields = dict(zip([k.value for k in node.keys], node.values, strict=True))
        code = next(arg.value for arg in fields["response"].keywords if arg.arg == "code")
        return ast.literal_eval(code), ast.literal_eval(fields["passed"])
    return ast.literal_eval(data["response"].rsplit(" code=", 1)[1]), data["passed"]


def run(code, bench, official=False):
    if not code:
        return "empty"
    # Restrict input to these reviewed, pinned RTL submissions. No arbitrary testbench tasks.
    clean = re.sub(r"//[^\n]*|/\*.*?\*/", "", code, flags=re.S)
    if set(re.findall(r"[$`][\w]+", clean)) - {"$clog2", "$error", "`timescale"}:
        raise ValueError("unexpected system task or directive")
    with tempfile.TemporaryDirectory() as td:
        Path(td, "code.sv").write_text(code)
        Path(td, "tb.sv").write_text(bench)
        top = [] if official else ["-s", "probe"]
        cmd = ["iverilog", "-g2012", *top, "-o", "sim", "code.sv", "tb.sv"]
        compiled = subprocess.run(cmd, cwd=td, capture_output=True, timeout=10)
        if compiled.returncode:
            return "compile"
        try:
            sim = subprocess.run(["vvp", "sim"], cwd=td, capture_output=True, timeout=5)
        except subprocess.TimeoutExpired:
            return "timeout"
        if sim.returncode:
            return "runtime"
        if official:
            if re.search(rb"\[FAIL\] Test [012]", sim.stdout + sim.stderr):
                return "fail"
            if b"[FAIL]" in sim.stdout + sim.stderr:
                return "unparsed_fail"
            return "pass" if b"[PASS]" in sim.stdout else "no_pass_marker"
        return "pass" if b"CHECK_OK" in sim.stdout else "fail"


def write(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def evaluate(root, out, initial=False):
    verify(root, ENG)
    records, sources = [], {}
    for n in range(2, 11):
        folder = root / "EngDesign-Open" / f"NS_PA_SS_{n:02}"
        bench = (folder / "tb.sv").read_text()
        for path in sorted((folder / "logs").glob("*.jsonl")):
            model, i = path.stem.split("_log_")[1].rsplit("_", 1)
            code, passed = candidate(path.read_text())
            assert passed is None or type(passed) is bool
            check = smoke(n)
            if initial and n == 3:
                # Preserve the original, incorrect read/read collision expectation for audit.
                check = check.replace("collision!==1", "collision!==0")
            short = run(code, check)
            full = run(code, bench, True)
            records.append(
                dict(
                    task=n,
                    model=model,
                    sample=int(i),
                    label="NA" if passed is None else int(passed),
                    probe=short,
                    retest=full,
                )
            )
            if n in (2, 9):
                name = "source" if n == 2 else "decoder"
                renamed = re.sub(r"\bmodule\s+model\b", "module " + name, code)
                local = [run(renamed, gray(w, name)) for w in (4, 8)]
                sources[n, model, i] = (renamed, short == "pass", bool(passed), local)
    assert len(records) == 324
    if initial:
        write(out / "initial.csv", records)
        return
    write(out / "candidates.csv", records)
    pairs = []
    for model in sorted({r["model"] for r in records}):
        for i, j in itertools.product("012", repeat=2):
            a, b = sources[2, model, i], sources[9, model, j]
            results = [run(a[0] + "\n" + b[0], gray(w, "chain")) for w in (4, 8)]
            pairs.append(
                dict(
                    model=model,
                    a=i,
                    b=j,
                    short=int(a[1] and b[1]),
                    labels=int(a[2] and b[2]),
                    source4=a[3][0],
                    source8=a[3][1],
                    decode4=b[3][0],
                    decode8=b[3][1],
                    chain4=results[0],
                    chain8=results[1],
                )
            )
    write(out / "pairs.csv", pairs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engdesign", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--initial", action="store_true", help="reproduce uncorrected probe only")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)
    evaluate(args.engdesign, args.out, args.initial)
