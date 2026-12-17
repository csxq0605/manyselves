from pathlib import Path
import asyncio,sys,json,tempfile,subprocess
from uuid import UUID
D=Path(__file__).resolve().parent
import os
sys.path.insert(0,os.environ['MANYSELVES_RUNTIME'])
from pydantic import BaseModel
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.durable import AgentSpec, DurablePack,FlowSpec,ToolSpec
from manyselves.runtime.services import RuntimeServicesView

from manyselves.runtime.loops.bus import MessageBus
from launch import worker as author
import time
prefix='fixture_' if 'fixture' in sys.argv else ''
async def run(root):
    async def member(item,ctx):
        role=item['key']
        async def code():
            return await asyncio.to_thread(author,prefix+role,role,item.get('inputs',[]))
        return await ctx.step('author_'+role,code)
    async def flow(v,ctx):
        t=time.time()
        roles=['first','second'] if sys.argv[1]=='vertical' else ['primitive']
        out=await ctx.map('independent_authors',[dict(key=k) for k in roles],member,concurrency=2,on_error='fail')
        handoff=[]
        for k in roles:
            f=Path(out.results[k])
            stem=k if k!='primitive' else 'gear'
            assert (f/(stem+'.py')).exists(),str(f)
            handoff.extend(f.glob(stem+'.*'))
        key='merge' if len(roles)==2 else 'assemble'
        end=await member(dict(key=key,inputs=handoff),ctx)
        return dict(roles=roles+[key],elapsed=time.time()-t,submission=end)
    bus=MessageBus()
    sv=RuntimeServicesView(workspace=root,bus=bus,agent_defaults=AgentDefaults(),active_provider=object(),global_knowledge_root=None)
    worker=asyncio.create_task(bus.process_queue())
    def build(**kw):raise AssertionError('unexpected model call')
    p=DurablePack('research','1','Offline',root,[FlowSpec('flow',flow)],agents=[],tools=[])
    b=p.bind(workspace=root,services=sv,loop_builder=build)
    try:
        await b.start(UUID(int=1),'flow',{})
        state=b.state_store.load('flow-'+UUID(int=1).hex)
        assert state.result,state.error
        r=state.result
        (D/('flow-'+prefix+sys.argv[1]+'.json')).write_text(json.dumps(r,indent=2))
        print('PASS',r)
    finally:
        await b.close()
        bus.shutdown()
        await worker
if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(asyncio.wait_for(run(Path(tmp)),1400))
