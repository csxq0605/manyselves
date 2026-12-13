import pytest


@pytest.fixture
def offline_pack(tmp_path, monkeypatch):
    (tmp_path / "pack.py").write_text(
        """from pathlib import Path
from pydantic import BaseModel
from manyselves.runtime.durable import DurablePack, FlowSpec


class Request(BaseModel):
    value: int


async def echo(request, ctx):
    ctx.publish("result", request.value)
    return request.value


PACK = DurablePack("offline", "1", "Offline echo", Path(__file__).parent,
                   [FlowSpec("offline", echo, input_model=Request)])
""", encoding="utf-8",
    )
    monkeypatch.setenv("MANYSELVES_CAPABILITY_DIR", str(tmp_path))
