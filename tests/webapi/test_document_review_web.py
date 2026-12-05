"""The sample pack document-review in the web service: listed with its form, started, a bad request turned away.

No model is configured here: the Run starts, freezes the document and reads
it, and stops at the first model turn.  A real run is asked of the user first.
"""

import asyncio
import json
from uuid import uuid4

import pytest

from tests.capabilities.document_review.synthetic import make_case
from tests.webapi.test_external_capability import _service

CASE = make_case(5)


async def _settled(client, url):
    async with asyncio.timeout(20):
        while True:
            response = await client.get(url)
            response.raise_for_status()
            run = response.json()
            if not run["run"]["active"]:
                return run
            await asyncio.sleep(0.02)


async def _start(client, document_path):
    return await client.post("/api/v1/runs", headers={"Idempotency-Key": str(uuid4())}, json={
        "workflowId": "document-review",
        "input": {"document_path": document_path, "checklist": CASE.checklist},
    })


@pytest.mark.asyncio
async def test_the_web_service_lists_and_starts_document_review(tmp_path):
    data = tmp_path / "work"
    async with _service(data) as client:
        workflows = (await client.get("/api/v1/workflows")).json()["workflows"]
        entry = next(w for w in workflows if w["id"] == "document-review")
        assert entry["runnable"] and entry["capabilityId"] == "document-review"
        assert any(w["id"] == "checklist-review" for w in workflows)  # the YAML pack it is compared with
        schema = (await client.get("/api/v1/workflows/document-review/input-schema")).json()["schema"]
        assert schema["required"] == ["document_path", "checklist"] and "signoff" in schema["properties"]

        (data / "trial/Inputs/rules.md").write_text(CASE.document, encoding="utf-8")
        started = await _start(client, "Inputs/rules.md")
        assert started.status_code == 202, started.text
        run_id = started.json()["runId"]
        await _settled(client, "/api/v1/runs/" + run_id)
        run_dir = data / "trial/Work/runs" / run_id
        assert (run_dir / "inputs/document.txt").read_text(encoding="utf-8") == CASE.document
        events = [json.loads(line) for line in (run_dir / "workflow-events.jsonl").read_text(encoding="utf-8").splitlines()]
        done = {event.get("action_id") for event in events if event.get("kind") == "action.completed"}
        begun = {event.get("action_id") for event in events if event.get("kind") == "action.started"}
        assert "load-document" in done and "read-document" in begun

        refused = await _start(client, "Inputs/rules.docx")
        assert refused.status_code == 422
        assert "只审 UTF-8 文本文件" in refused.json()["error"]["message"]
