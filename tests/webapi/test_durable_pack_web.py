import json
from uuid import uuid4

import pytest

from tests.webapi.test_external_capability import _service, _settled_run


@pytest.mark.asyncio
async def test_web_service_lists_validates_and_starts_pack(tmp_path, offline_pack):
    data = tmp_path / "work"
    async with _service(data) as client:
        workflows = (await client.get("/api/v1/workflows")).json()["workflows"]
        entry = next(w for w in workflows if w["id"] == "offline")
        assert entry["runnable"] and entry["capabilityId"] == "offline"
        assert any(w["id"] == "full-report" for w in workflows)
        schema = (await client.get("/api/v1/workflows/offline/input-schema")).json()["schema"]
        assert schema["required"] == ["value"]

        async def start(value):
            return await client.post("/api/v1/runs", headers={"Idempotency-Key": str(uuid4())},
                                     json={"workflowId": "offline", "input": {"value": value}})

        started = await start(7)
        assert started.status_code == 202, started.text
        run_id = started.json()["runId"]
        run = await _settled_run(client, "/api/v1/runs/" + run_id)
        assert run["run"]["status"] == "completed"
        root = data / "trial/Work/runs" / run_id
        assert json.loads((root / "start-input.json").read_text(encoding="utf-8")) == {"value": 7}
        events = (root / "workflow-events.jsonl").read_text(encoding="utf-8").splitlines()
        assert {"workflow.started", "workflow.completed"} <= {json.loads(e)["kind"] for e in events}
        refused = await start("bad")
        assert refused.status_code == 422
        assert "value" in refused.json()["error"]["message"]
