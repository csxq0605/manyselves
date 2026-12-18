import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from research.authority.rtl.generate import DEV, EXCLUDED, HOLDOUT, TASKS, proposal
from research.authority.runtime import run_flow


def test_split_and_inputs():
    assert sorted((*DEV, *HOLDOUT, *EXCLUDED)) == list(range(1, 157))
    assert (len(DEV), len(HOLDOUT), len(TASKS)) == (33, 119, 152)
    assert {146, 154} <= set(DEV)
    requests = [proposal("Design this.", 145, i) for i in range(3)]
    assert len({r["seed"] for r in requests}) == 3
    for request in requests:
        assert request["messages"][-1]["content"] == "Design this."
        assert "145" not in str(request["messages"])


async def test_durable_local_model_bridge_and_idempotency(tmp_path):
    received = []

    class FakeModel(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "model": body["model"],
                        "choices": [{"message": {"content": "abcd"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 5},
                    }
                ).encode()
            )

    server = HTTPServer(("127.0.0.1", 0), FakeModel)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    async def plan(runtime):
        return await runtime.ask("author0", **proposal("public", 5, 0))

    try:
        args = (tmp_path, {"trial": 1}, plan)
        result = await run_flow(*args, port=server.server_port)
        assert result["text"] == "abcd" and result["used"]["tokens"] == 14
        assert result == await run_flow(*args, port=server.server_port)
        assert len(received) == 1
        assert received[0]["messages"][-1]["content"] == "public"
        with pytest.raises(ValueError):
            await run_flow(tmp_path, {"trial": 2}, plan, port=server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
