import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from manyselves.config.schema import AppConfig
from manyselves.webapi.dependencies import get_runtime_host
from manyselves.webapi.main import create_app
from manyselves.webapi.settings import WebSettings
from tests.webapi.auth_helpers import login
from tests.webapi.test_conversations_agents_reporting import ResourceRuntimeHost
from tests.webapi.test_projects_and_files import acquire_controller


@asynccontextmanager
async def _service(data_root: Path):
    app = create_app(WebSettings(data_root=data_root, initial_project_id="trial"))
    host = ResourceRuntimeHost(AppConfig())
    app.dependency_overrides[get_runtime_host] = lambda: host
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
    ) as client:
        await login(client)
        client.headers.update(await acquire_controller(client))
        yield client


async def _settled_run(client, url):
    async with asyncio.timeout(10):
        while True:
            response = await client.get(url)
            response.raise_for_status()
            run = response.json()
            if not run["run"]["active"]:
                return run
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_external_equipment_register_survives_service_restart(tmp_path, monkeypatch):
    (tmp_path / "pack.py").write_text(
        r"""from pathlib import Path
from manyselves.runtime.durable import DurablePack, FlowSpec


async def verify(items, ctx):
    schema = {"type": "object", "required": ["serial"],
              "properties": {"serial": {"type": "string", "pattern": r"\S"}}}
    result = {}
    for key, item in items.items():
        result[key] = item or await ctx.wait_input(key, prompt="Serial", schema=schema)
    ctx.publish("result", result)
    return result


PACK = DurablePack("equipment", "1", "Register", Path(__file__).parent,
                   [FlowSpec("verify-equipment-register", verify)])
""", encoding="utf-8",
    )
    monkeypatch.setenv("MANYSELVES_CAPABILITY_DIR", str(tmp_path))
    data = tmp_path / "work"
    async with _service(data) as client:
        workflows = (await client.get("/api/v1/workflows")).json()["workflows"]
        assert any(w["id"] == "verify-equipment-register" and w["runnable"] for w in workflows)
        started = await client.post("/api/v1/runs", headers={"Idempotency-Key": str(uuid4())}, json={
            "workflowId": "verify-equipment-register",
            "input": {"P-01": {"serial": "K17"}, "P-02": None, "P-03": None},
        })
        assert started.status_code == 202, started.text
        run_url = "/api/v1/runs/" + started.json()["runId"]
        first = (await _settled_run(client, run_url))["waitingInput"][0]
        assert first["step_key"] == "P-02"

    async with _service(data) as client:
        async def submit(prompt, serial):
            return await client.post(run_url + "/input", headers={"Idempotency-Key": str(uuid4())},
                                     json={"inputId": prompt["input_id"], "values": {"serial": serial}})

        assert (await _settled_run(client, run_url))["waitingInput"] == [first]
        assert (await submit(first, " ")).status_code == 422
        assert (await submit(first, "K18")).status_code == 202
        second = (await _settled_run(client, run_url))["waitingInput"][0]
        assert second["step_key"] == "P-03"
        assert (await submit(first, "stale")).status_code == 422
        assert (await submit(second, "K19")).status_code == 202
        assert (await _settled_run(client, run_url))["run"]["status"] == "completed"
        result = (await client.get(run_url + "/outputs")).json()["outputs"][0]
        assert result["value"] == {
            "P-01": {"serial": "K17"}, "P-02": {"serial": "K18"}, "P-03": {"serial": "K19"},
        }
