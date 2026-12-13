from uuid import UUID

from pydantic import BaseModel

from manyselves.config.schema import AgentDefaults
from manyselves.runtime.durable import AgentSpec, DurablePack, FlowSpec
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop

CMD = UUID(int=1)
RUN = f"flow-{CMD.hex}"


class Answer(BaseModel):
    n: int


def bind(root, flow, *, script=None, loops=None, bus=None, **options):
    pack = DurablePack("demo", "1.0.0", "Offline", root, [FlowSpec("flow", flow)],
                       agents=[AgentSpec("writer", "Write answers")], **options)
    if script is None:
        return pack.bind(workspace=root, services=None)
    (root / "prompt.md").write_text("Answer", encoding="utf-8")
    services = RuntimeServicesView(workspace=root, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)

    def build(**kwargs):
        loop = ScriptedLoop(services.bus, script, kwargs)
        loops.append(loop)
        return loop

    return pack.bind(workspace=root, services=services, loop_builder=build)
