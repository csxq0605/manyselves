import sys

from manyselves.runtime.cli_agents import Check, feedback, run_check

RESTRICTED = (
    "import builtins, sys\n"
    "allowed = {k: getattr(builtins, k) for k in ('range', 'len', 'print', 'list', '__import__')}\n"
    "src = open('final.py').read()\n"
    "try:\n    exec(compile(src, 'final.py', 'exec'), {'__builtins__': allowed})\n"
    "except Exception as e:\n    print('{\"passed\": false, \"error\": \"%s\"}' % type(e).__name__); sys.exit(0)\n"
    "print('{\"passed\": true}')\n"
)


async def test_check_in_target_namespace_catches_what_plain_python_misses(tmp_path):
    (tmp_path / "final.py").write_text("teeth = list(reversed([1, 2, 3]))\n", encoding="utf-8")
    plain = await run_check(Check(name="plain", argv=[sys.executable, "-B", "final.py"]), tmp_path)
    target = await run_check(Check(name="target", argv=[sys.executable, "-B", "-c", RESTRICTED]), tmp_path)
    assert plain.passed and not target.passed
    assert target.verdict == {"passed": False, "error": "NameError"}
    assert "check target failed" in feedback([plain, target])


async def test_check_cannot_change_the_subject(tmp_path):
    (tmp_path / "a.txt").write_text("keep", encoding="utf-8")
    result = await run_check(Check(name="w", argv=[sys.executable, "-c", "open('a.txt','w').write('x')"]), tmp_path)
    assert result.passed and (tmp_path / "a.txt").read_text() == "keep"


async def test_check_timeout_fails(tmp_path):
    result = await run_check(Check(name="slow", argv=[sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.3), tmp_path)
    assert result.timed_out and not result.passed
