"""Input-only RTL checks. This module does not read any benchmark files.

Use an isolated offline runner and a trusted Icarus installation. The restricted
source language and process limits are defense in depth, not a sandbox.
"""

import hashlib
import os
import random
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

BULLET = re.compile(
    r"^[ \t]*-[ \t]+(input|output)[ \t]+(\w+)[ \t]*"
    r"(?:\([ \t]*(\d+)[ \t]+bits?\))?,?[ \t]*$",
    re.M,
)
ANSI = re.compile(r"\b(input|output)\s+(?:reg\s+)?(?:\[(\d+):0\]\s*)?(\w+)")
PORT = re.compile(r'\.port_info (\d+) /(\w+) (\d+) "(\w+)";')
CLOCK = {"clk", "clock"}
RESET = {"reset": 1, "areset": 1, "ar": 1, "resetn": 0, "aresetn": 0}
PURE = {"$clog2", "$bits", "$signed", "$unsigned", "$countones", "$onehot", "$onehot0"}
VERSION = "probe-v1"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Port:
    kind: str
    name: str
    bits: int


def interface(spec):
    """Read visible port descriptions, including prompts asking to fix an interface."""
    ports = [Port(k, n, int(w or "1")) for k, n, w in BULLET.findall(spec)]
    repairs = []
    if not ports:
        header = re.search(r"module\s+TopModule\s*\((.*?)\)\s*;", spec, re.S)
        if not header:
            raise ValueError("no interface in specification")
        ports = [Port(k, n, int(w or 0) + 1) for k, w, n in ANSI.findall(header[1])]
        if "8-bit 2-to-1 mux" in spec:
            ports = [Port(p.kind, p.name, 8) if p.name == "out" else p for p in ports]
            repairs.append("mux-output-width")
    if "single D flip-flop" in spec and Port("input", "q", 1) in ports:
        ports = [Port("output", "q", 1) if p.name == "q" else p for p in ports]
        repairs.append("dff-output-direction")
    if (
        not any(p.kind == "output" for p in ports)
        or len({p.name for p in ports}) != len(ports)
        or any(p.bits <= 0 or not re.fullmatch("[A-Za-z_]\\w*", p.name) for p in ports)
    ):
        raise ValueError("ambiguous interface")
    return tuple(ports), tuple(repairs)


def extract(text):
    # No invention of a missing endmodule or repair of an incomplete answer.
    body = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
    start = re.search(r"\bmodule\b", body)
    ends = list(re.finditer(r"\bendmodule\b", body))
    if not start or not ends or start.start() > ends[-1].start():
        return ""
    return body[start.start() : ends[-1].end()].strip() + "\n"


def restricted(source):
    return bool(
        source
        and source.isascii()
        and not any(c in source for c in ('"', "`", "\\", "\0"))
        and not re.search(
            r"\b(import|export|bind|program|config|primitive|force|release)\b", source
        )
        and not (set(re.findall(r"\$[\w$]*", source)) - PURE)
    )


def stimuli(ports):
    """Vectors in visible input-port order, excluding the implicit clock."""
    inputs = [p for p in ports if p.kind == "input" and p.name not in CLOCK]
    width = sum(p.bits for p in inputs)
    clock = any(p.kind == "input" and p.name in CLOCK for p in ports)
    rng = random.Random(1091)
    mask = (1 << width) - 1
    if not clock:
        if width <= 8:
            numbers = list(range(1 << width))
        else:
            k = min(width, 32)
            positions = [i * (width - 1) // (k - 1) for i in range(k)]
            numbers = [0, mask, mask // 3, mask - mask // 3]
            numbers.extend((1 << i) ^ j for i in positions for j in [0, mask])
            numbers.extend(rng.getrandbits(width) for _ in range(128))
    else:
        numbers = [0] * 6 + [mask] * 20 + [0] * 20 + [mask, 0] * 10
        numbers.extend(rng.getrandbits(width) for _ in range(160))
    for t, number in enumerate(numbers):
        result = {}
        remaining = width
        for p in inputs:
            remaining -= p.bits
            v = (number >> remaining) & ((1 << p.bits) - 1)
            if clock and p.name in RESET:
                v = RESET[p.name] ^ int(t not in (0, 1, 2, 44, 45, 121))
            result[p.name] = v
        yield result


def harness(ports):
    """Sample one unit after each vector change and one unit after each rising edge."""
    code = ["module evidence_probe;"]
    wires = []
    outputs = []
    clocks = []
    for p in ports:
        kind = "reg" if p.kind == "input" else "wire"
        code.append(f"{kind} [{p.bits - 1}:0] ev_{p.name};")
        wires.append(f".{p.name}(ev_{p.name})")
        if p.kind == "output":
            outputs.append("ev_" + p.name)
        elif p.name in CLOCK:
            clocks.append(p.name)
    if len(clocks) > 1:
        raise ValueError("multiple clocks")
    code.append("TopModule evidence_dut(" + ",".join(wires) + ");")
    code.append("initial begin")
    if clocks:
        clk = "ev_" + clocks[0]
        code.append(f"{clk}=0;")
    for vector in stimuli(ports):
        code.extend(f"ev_{n}={v.bit_length() or 1}'h{v:x};" for n, v in vector.items())
        sample = '#1 $display("sig=%b", {' + ",".join(outputs) + "});"
        code.append(sample)
        if clocks:
            code.append(f"#1 {clk}=1;")
            code.append(sample)
        if clocks:
            code.append(f"#1 {clk}=0; #1;")
    code.extend(["$finish;", "end", "endmodule"])
    return "\n".join(code) + "\n"


def run(folder, argv, seconds=10):
    """Bound stdout, stderr, CPU, address space and wall time for one tool invocation."""
    executable = shutil.which(argv[0])
    if not executable:
        raise FileNotFoundError(argv[0])
    command = [
        "prlimit",
        "--core=0",
        "--fsize=16777216",
        "--as=536870912",
        f"--cpu={seconds}",
        "--",
        executable,
        *argv[1:],
    ]
    env = dict(PATH=os.defpath, HOME=str(folder), TMPDIR=str(folder), LC_ALL="C")
    stdout, stderr = folder / "stdout", folder / "stderr"
    with stdout.open("wb") as out, stderr.open("wb") as err:
        proc = subprocess.Popen(
            command,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
        try:
            rc = proc.wait(timeout=3 * seconds)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            return -1, "", "process timeout"
    return rc, stdout.read_text(errors="replace"), stderr.read_text(errors="replace")


@dataclass(frozen=True)
class Check:
    state: str
    trace: tuple[str, ...] = ()
    detail: str = ""

    @property
    def key(self):
        return digest("\n".join(self.trace)) if self.state == "observed" else None


def compare_ports(netlist, expected):
    line = '.scope module, "evidence_dut" "TopModule"'
    if netlist.count(line) != 1:
        raise RuntimeError("Icarus 12 scope not found or ambiguous")
    block = netlist.split(line)[1].split(".scope ", 1)[0]
    got = tuple(Port(k.lower(), n, int(w)) for i, k, w, n in PORT.findall(block))
    if len(got) != len(expected) or set(got) != set(expected):
        return "ports", f"actual {got}, expected {expected}"
    return "ok", "" if got == expected else "reordered"


def check(spec, text):
    source = extract(text)
    if not restricted(source):
        return Check("restricted" if source else "incomplete")
    ports, _ = interface(spec)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "dut.sv").write_text(source)
        (folder / "probe.sv").write_text(harness(ports))
        status, _, err = run(
            folder,
            ["iverilog", "-g2012", "-s", "evidence_probe", "-o", "sim", "dut.sv", "probe.sv"],
        )
        if status:
            return Check("compile", detail=err[:600])
        outcome, note = compare_ports((folder / "sim").read_text(), ports)
        if outcome != "ok":
            return Check(outcome, detail=note)
        status, stdout, err = run(folder, ["vvp", "-n", "sim"])
        if status:
            return Check("simulation", detail=err[:600])
        trace = tuple(re.findall(r"^sig=([01xz]+)$", stdout, flags=re.M))
        width = sum(p.bits for p in ports if p.kind == "output")
        samples = sum(1 for _ in stimuli(ports))
        if any(p.kind == "input" and p.name in CLOCK for p in ports):
            samples *= 2
        if len(trace) != samples or any(len(x) != width for x in trace):
            return Check("trace")
        return Check("observed", trace, note)
