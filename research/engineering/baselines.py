"""Re-score three manually modelled problems with the upstream evaluators."""

import argparse
import contextlib
import io
import json
import runpy
import subprocess
from pathlib import Path
from types import SimpleNamespace

import control
from replay import PIN
from scipy import signal


def candidates():
    b, a = signal.iirnotch(120, 30, fs=2000)
    yield (
        "AV_02",
        "notch",
        dict(order=2, coeffs_numerator=b.tolist(), coeffs_denominator=a.tolist()),
    )
    taps = signal.firwin(321, 3750, fs=48000, window=("kaiser", 5.65))
    yield "AV_03", "FIR", dict(order=320, coeffs=(taps * 0.98).tolist(), stpbnd=4000, decim=6)
    # C(s) = gain * (s² + 10s + 20) / s, closed loop gain/(s+gain).
    for gain in (60, 10):
        yield "XG_13", f"PID_{gain}", dict(Kp=10 * gain, Ki=20 * gain, Kd=gain)


def evaluate(repo):
    sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
    if sha != PIN:
        raise ValueError(f"expected EngDesign at {PIN}")
    for task, label, config in candidates():
        path = repo / "EngDesign-Open" / task / "evaluate.py"
        with contextlib.redirect_stdout(io.StringIO()):
            fn = runpy.run_path(str(path))["evaluate_llm_response"]
            passed, details, score, _ = fn(SimpleNamespace(config=SimpleNamespace(**config)))
        if score is None:
            raise ValueError(details)
        row = dict(task=task, design=label, passed=bool(passed), score=round(float(score), 6))
        if task == "XG_13":
            t = details["Settling Time (s)"]
            overshoot = details["Overshoot (%)"]
            plant = control.tf([1], [1, 10, 20])
            pid = control.tf([config["Kd"], config["Kp"], config["Ki"]], [1, 0])
            error = abs(1 - control.dcgain(control.feedback(pid * plant, 1)))
            row.update(
                settling_s=round(float(t), 6),
                overshoot_percent=round(float(overshoot), 6),
                prompt_pass=bool(
                    details["Stability"] and t < 0.2 and overshoot < 5 and error < 1e-9
                ),
            )
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    print(json.dumps(list(evaluate(parser.parse_args().repo)), indent=2))
