"""Run reference controls and paired timing interventions, without any model calls."""

import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

PIN = "c498220d0a52248f8e3fdffe279075215bde2da6"
TIMER = Path(__file__).with_name("timer.sv")


def verdict(log):
    match = re.search(r"^Mismatches: (\d+) in (\d+) samples$", log, re.M)
    counts = tuple(map(int, match.groups())) if match else (None, None)
    if "TIMEOUT" in log:
        return "timeout", *counts
    if not match or not counts[1]:
        return "invalid", *counts
    return "mismatch" if counts[0] else "pass", *counts


def simulate(source, test, ref):
    with TemporaryDirectory() as tmp:
        Path(tmp, "dut.sv").write_text(source)
        Path(tmp, "test.sv").write_text(test)
        compile_cmd = [
            "iverilog",
            "-Wall",
            "-Winfloop",
            "-Wno-timescale",
            "-g2012",
            "-s",
            "tb",
            "-o",
            "sim",
            "dut.sv",
            "test.sv",
            str(ref),
        ]
        compiled = subprocess.run(compile_cmd, cwd=tmp, timeout=30, text=True, capture_output=True)
        if compiled.returncode:
            print(ref.name, compiled.stderr, file=sys.stderr)
            return "compile_error", None, None
        run = subprocess.run(
            ["vvp", "sim"], cwd=tmp, text=True, check=True, capture_output=True, timeout=30
        )
        return verdict(run.stdout)


def timer_variant(control, path):
    code = TIMER.read_text()
    if control:
        code = code.replace("|| (state == BIT1);", "|| (state == BIT1) || (state == BIT0);")
    if path:
        code = code.replace(
            "remaining <= next_duration;", "remaining <= {duration[2:0], serial_in};"
        )
    return code


def trials(dataset, full):
    for ref in sorted(dataset.glob("Prob*_ref.sv")):
        task = ref.name.split("_")[0]
        if not full and task not in {"Prob146", "Prob154", "Prob156"}:
            continue
        test = ref.with_name(ref.name.replace("_ref.sv", "_test.sv")).read_text()
        gold = ref.read_text().replace("RefModule", "TopModule")
        variants = {"reference": gold}
        if task == "Prob156":
            for c in (0, 1):
                for p in (0, 1):
                    variants[f"c{c}p{p}"] = timer_variant(c, p)
        for name, code in variants.items():
            result = simulate(code, test, ref)
            yield task, "original", name, *result
            if result[0] == "timeout" and test.count("#1000000") == 1:
                longer = test.replace("#1000000", "#4000000")
                yield task, "extended", name, *simulate(code, longer, ref)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--all", action="store_true", help="check all 156 reference controls")
    args = parser.parse_args()
    root = args.repo.resolve()
    sha = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
    if sha != PIN:
        parser.error(f"expected verilog-eval at {PIN}")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["task", "bench", "variant", "status", "mismatches", "samples"])
    writer.writerows(trials(root / "dataset_spec-to-rtl", args.all))
