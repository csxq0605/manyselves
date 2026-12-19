import json

import pytest

from research.authority.rtl.audit import Replay
from research.authority.rtl.probe import digest
from research.authority.rtl.score import grade
from research.authority.runtime import DEFAULT_MODEL


def save(path, record):
    path.write_text(json.dumps(record))


async def test_replay_checks_ledger_request_and_file(tmp_path):
    path = tmp_path / "Work/runs/id/cli/sample/attempt-1"
    (path / "work").mkdir(parents=True)
    request = dict(messages=[], seed=7, temperature=0.0)
    prompt = dict(**request, cache_prompt=False, top_p=0.95, top_k=20, min_p=0, model=DEFAULT_MODEL)
    save(path / "prompt.txt", prompt)
    counts = dict(input_tokens=111, output_tokens=42, cached_input_tokens=0)
    reply = dict(
        model=DEFAULT_MODEL,
        text="answer",
        finish="stop",
        **counts,
        timings=dict(cache_n=0, prompt_n=111, predicted_n=42, prompt_ms=3, predicted_ms=9),
    )
    save(path / "work/reply.json", reply)
    save(
        path / "result.json",
        dict(
            step="sample",
            principal="sample",
            attempt=1,
            seconds=5,
            returncode=0,
            manifest={"reply.json": digest(json.dumps(reply))},
            usage=dict(**counts, reported=True),
        ),
    )
    billed = dict(tokens=153, cli_seconds=5)
    events = [
        dict(resource=k, principal="sample", amount=v, granted=True, note=dict(attempt=1))
        for k, v in billed.items()
    ]
    save(tmp_path / "ledger.json", dict(used=billed, events=events))
    calls = {}
    replay = Replay(tmp_path, calls)
    answer = await replay.ask("sample", **request)
    save(tmp_path / "result.json", dict(answer, used=billed))
    replay.finish(answer)
    assert calls["sample"]["hash"] == digest("answer")
    with pytest.raises(ValueError, match="duplicate"):
        await replay.ask("sample", **request)
    with pytest.raises(ValueError, match="payload"):
        await Replay(tmp_path, {}).ask("sample", **dict(request, seed=9))
    events[0]["amount"] += 2
    save(tmp_path / "ledger.json", dict(used=billed, events=events))
    with pytest.raises(ValueError, match="bill"):
        await Replay(tmp_path, {}).ask("sample", **request)
    save(path / "work/reply.json", dict(reply, text="different"))
    with pytest.raises(ValueError, match="invalid result"):
        await Replay(tmp_path, {}).ask("sample", **request)


def test_grade_strips_text_and_retains_denominator(monkeypatch):
    from research.authority.rtl import score

    monkeypatch.setattr(score, "prompt", lambda root, t: "spec")
    calls = []

    def evaluate(root, task, text):
        calls.append(text)
        return ("pass", 0, 22) if text else ("incomplete", None, None)

    monkeypatch.setattr(score, "evaluate", evaluate)
    versions = {
        str(k): dict(source=t, hash=digest(t))
        for k, t in enumerate(["candidate text", "", "candidate text"])
    }
    record = dict(task=7, spec_hash=digest("spec"), versions=versions)
    result = grade(None, 7, record)
    assert len(calls) == 3
    assert "candidate text" not in json.dumps(result)
    assert result["versions"]["1"]["official"] == "incomplete"
    assert result["versions"]["0"]["samples"] == 22
    versions["1"]["hash"] = "bad"
    with pytest.raises(ValueError, match="mismatch"):
        grade(None, 7, record)
