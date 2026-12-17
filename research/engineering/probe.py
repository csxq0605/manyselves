"""Check loading with public vectors, then measure the two repairs with ManySelves."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from rtl import timer_variant


def check():
    bench = Path(__file__).with_name("load_probe.sv")
    subprocess.run(
        ["iverilog", "-g2012", "-s", "load_probe", "-o", "sim", "timer.sv", bench], check=True
    )
    log = subprocess.check_output(["vvp", "sim"], text=True)
    separate, simultaneous = [list(map(int, line.split())) for line in log.splitlines()]
    if separate[0] != 0 or simultaneous[0] != 1 or separate[2] != simultaneous[2]:
        raise ValueError(log)
    return dict(
        passed=separate[2] == 0,
        load_only_errors=separate[1],
        simultaneous_errors=simultaneous[1],
        integrated_errors=separate[2],
    )


async def measure():
    from manyselves.runtime.cli_agents import (
        Check,
        Constraint,
        Part,
        measure_contributions,
        revise_plan,
        run_check,
    )

    observations = {}
    probe = Check(name="load", argv=[sys.executable, str(Path(__file__).resolve()), "--check"])

    async def evaluate(selection):
        control, path = int("control" in selection), int("path" in selection)
        with TemporaryDirectory() as tmp:
            subject = Path(tmp, "timer.sv")
            subject.write_text(timer_variant(control, path))
            result = await run_check(probe, subject)
        if result.returncode != 0 or not result.verdict:
            raise RuntimeError(result.output_tail)
        observations[f"c{control}p{path}"] = result.verdict
        return float(result.passed)

    units = ["control", "path"]
    measured = await measure_contributions(evaluate, units)
    revision = revise_plan(
        [Part(id=u) for u in units],
        [Constraint(id="load", parts=units, mode="convention")],
        units,
        {u: [u] for u in units},
        measured,
    )
    return dict(
        observations=observations,
        interaction=measured.interaction,
        keep=revision.keep,
        reverted=revision.reverted,
        coupled=revision.coupled,
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print(json.dumps(check()))
    else:
        print(json.dumps(asyncio.run(measure()), indent=2, sort_keys=True))
