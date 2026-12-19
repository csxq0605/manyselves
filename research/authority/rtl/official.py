"""Post-selection evaluation only. The selection runtime must never import this module."""

from pathlib import Path
from tempfile import TemporaryDirectory

from research.authority.rtl.probe import extract, restricted, run
from research.engineering.rtl import verdict


def evaluate(root, task, text):
    """Run the original pinned testbench even for a rejected proposal when it is safe."""
    source = extract(text)
    if not restricted(source):
        return ("restricted" if source else "incomplete"), None, None
    dataset = root / "dataset_spec-to-rtl"
    (ref,) = dataset.glob(f"Prob{task:03d}_*_ref.sv")
    (test,) = dataset.glob(f"Prob{task:03d}_*_test.sv")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "dut.sv").write_text(source)
        (folder / "test.sv").write_bytes(test.read_bytes())
        (folder / "ref.sv").write_bytes(ref.read_bytes())
        rc, _, _ = run(
            folder,
            [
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
                "ref.sv",
            ],
            seconds=30,
        )
        if rc:
            return "compile_error", None, None
        rc, stdout, _ = run(folder, ["vvp", "-n", "sim"], seconds=30)
        if rc:
            return "simulation_error", None, None
        return verdict(stdout)
