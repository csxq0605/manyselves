"""Generate the real declaration of the running example (stub tools) under base/."""
import os, sys, yaml, shutil
root = sys.argv[1]
shutil.rmtree(root, ignore_errors=True)
for d in ("agents","workflows","tasks","contracts","tools","outputs"):
    os.makedirs(f"{root}/{d}")
def w(path, obj):
    with open(f"{root}/{path}", "w", encoding="utf-8") as f:
        yaml.safe_dump(obj, f, allow_unicode=True, sort_keys=False)
CAP="multi-object-check"
w("capability.yaml", dict(id=CAP, version="1.0.0", description="running example",
  agents="./agents", workflows="./workflows", tasks="./tasks", contracts="./contracts",
  tools="./tools", outputs="./outputs",
  libraries=["/home/user/manyselves/manyselves/definitions/standard"],
  entrypoints=["multi-object-check"]))
obj = lambda c: {"type":"object","title":c}
contracts = ["check-request","input-records","value-table","reading","object-judgements",
  "judgement-table","link-findings","object-review","object-review-finding","brief",
  "explanation","conclusions","check-result","judge-input","review-input","summary-input","merge-input","assemble-input"]
for c in contracts:
    w(f"contracts/{c}.yaml", dict(id=c, version="1.0.0", description=c, adapter="json_schema", schema=obj(c)))
def agent(name, accepts, produces):
    with open(f"{root}/agents/{name}.md","w") as f:
        f.write("---\n"+yaml.safe_dump(dict(id=name,version="1.0.0",description=name,tools=[],accepts=accepts,produces=produces),sort_keys=False)+"---\n角色指令。\n")
agent("checker", ["input-records","judge-input","object-review-finding"], ["reading","object-judgements"])
agent("reviewer", ["review-input"], ["object-review"])
agent("writer", ["brief"], ["explanation"])
def task(tid, agent_, i, o):
    w(f"tasks/{tid}.yaml", dict(id=tid,version="1.0.0",description=tid,agent=agent_,objective="目标",
      input_contract=i,output_contract=o,constraints=[],tools=[],recovery="typed-turn-recovery"))
task("read-material","checker","input-records","reading")
task("judge-object","checker","judge-input","object-judgements")
task("redo-by-finding","checker","object-review-finding","object-judgements")
task("review-judgements","reviewer","review-input","object-review")
task("write-explanation","writer","brief","explanation")
def tool(tid,i,o):
    w(f"tools/{tid}.yaml", dict(id=tid,version="1.0.0",description=tid,implementation=f"capability:{CAP}:{tid}",
      input_contract=i,output_contract=o,side_effect="pure_read",parallel_safe=True,model_visible=False))
tool("prepare-input","check-request","input-records")
tool("read-values","input-records","value-table")
tool("check-refs","object-judgements","object-judgements")
tool("build-table","object-judgements","judgement-table")
tool("check-links","judgement-table","link-findings")
tool("merge-by-id","merge-input","judgement-table")
tool("summarize","summary-input","conclusions")
tool("make-brief","judgement-table","brief")
tool("assemble","assemble-input","check-result")
w("outputs/check-result.yaml", dict(id="check-result",version="1.0.0",description="r",output_type="value",contract="check-result",label="检查结论"))
judge = dict(id="judge-object",version="1.0.0",description="one object",tasks=["judge-object"],recovery=["typed-turn-recovery"],
  output_contract="object-judgements",state=dict(item=None,object_name=None,reading_conversation=None,values=None),
  actions=[
   dict(id="fork",kind="fork_conversation",source_variable="reading_conversation",conversation_key="judge",key_variable="object_name",mode="run",output_variable="judge_conversation"),
   dict(id="judge-input",kind="set_variable",variable="judge_input",value_variables=dict(object="item",values="values")),
   dict(id="judge",kind="invoke_agent",agent="checker",task="judge-object",conversation_variable="judge_conversation",input_variable="judge_input",output_variable="judgement"),
   dict(id="self-check",kind="invoke_tool",tool="check-refs",input_variable="judgement",output_variable="judgement"),
   dict(id="finish",kind="end_workflow",output_variable="judgement",output_name="result")])
w("workflows/judge-object.yaml", judge)
rework = dict(id="rework-object",version="1.0.0",description="redo",tasks=["redo-by-finding"],recovery=["typed-turn-recovery"],
  output_contract="object-judgements",state=dict(item=None,object_name=None),
  actions=[
   dict(id="resolve",kind="resolve_conversation",agent="checker",conversation_key="judge",key_variable="object_name",mode="run",output_variable="judge_conversation"),
   dict(id="redo",kind="invoke_agent",agent="checker",task="redo-by-finding",conversation_variable="judge_conversation",input_variable="item",output_variable="fixed"),
   dict(id="finish",kind="end_workflow",output_variable="fixed",output_name="result")])
w("workflows/rework-object.yaml", rework)
main = dict(id="multi-object-check",version="1.0.0",description="main",
  tasks=["read-material","review-judgements","write-explanation"],recovery=["typed-turn-recovery"],outputs=["check-result"],
  input_contract="check-request",input_variable="request",output_contract="check-result",
  state=dict(review_table={}),
  actions=[
   dict(id="prepare",kind="invoke_tool",tool="prepare-input",input_variable="request",output_variable="records"),
   dict(id="read-values",kind="invoke_tool",tool="read-values",input_variable="records",output_variable="values"),
   dict(id="open-reading",kind="create_conversation",agent="checker",conversation_key="reading",mode="run",output_variable="reading_conversation"),
   dict(id="read",kind="invoke_agent",agent="checker",task="read-material",conversation_variable="reading_conversation",input_variable="records",output_variable="reading"),
   dict(id="objects",kind="set_variable",variable="objects",value_variable="records",field="objects"),
   dict(id="judge-all",kind="map",items_variable="objects",key_field="name",workflow="judge-object",key_input_variable="object_name",
        input_variables=dict(reading_conversation="reading_conversation",values="values"),output_variable="judgements",max_concurrency=2),
   dict(id="build-table",kind="invoke_tool",tool="build-table",input_variable="judgements",output_variable="table"),
   dict(id="link-check",kind="invoke_tool",tool="check-links",input_variable="table",output_variable="link_findings"),
   dict(id="open-review",kind="create_conversation",agent="reviewer",conversation_key="review",mode="run",output_variable="review_conversation"),
   dict(id="review-input",kind="set_variable",variable="review_input",value_variables=dict(table="table",links="link_findings")),
   dict(id="review",kind="invoke_agent",agent="reviewer",task="review-judgements",conversation_variable="review_conversation",input_variable="review_input",output_variable="review"),
   dict(id="review-list",kind="set_variable",variable="review_list",value_variable="review",field="findings"),
   dict(id="record-review",kind="upsert_records",table_variable="review_table",records_variable="review_list",record_contract="object-review-finding"),
   dict(id="rework",kind="map",items_variable="review_table",where=[dict(field="severity",operator="eq",value="blocking")],workflow="rework-object",
        key_input_variable="object_name",output_variable="reworked"),
   dict(id="merge",kind="invoke_tool",tool="merge-by-id",input_variables=dict(table="table",reworked="reworked"),output_variable="table"),
   dict(id="relink",kind="invoke_tool",tool="check-links",input_variable="table",output_variable="final_links"),
   dict(id="summarize",kind="invoke_tool",tool="summarize",input_variables=dict(table="table",links="final_links"),output_variable="conclusions"),
   dict(id="brief",kind="invoke_tool",tool="make-brief",input_variable="table",output_variable="brief"),
   dict(id="open-writing",kind="create_conversation",agent="writer",conversation_key="writing",mode="run",output_variable="writing_conversation"),
   dict(id="write",kind="invoke_agent",agent="writer",task="write-explanation",conversation_variable="writing_conversation",input_variable="brief",output_variable="explanation"),
   dict(id="assemble",kind="invoke_tool",tool="assemble",input_variables=dict(conclusions="conclusions",explanation="explanation"),output_variable="result"),
   dict(id="publish",kind="publish_result",output="check-result",input_variable="result",output_name="result"),
   dict(id="finish",kind="end_workflow",output_variable="result",output_name="result")])
variant = os.environ.get("VARIANT","base")
acts = main["actions"]
idx = {a["id"]:i for i,a in enumerate(acts)}
if variant in ("dataflow","dataflow-init"):
    # relink only when some object was reworked: if before relink, else straight to summarize
    acts.insert(idx["relink"], dict(id="any-rework",kind="if",condition=dict(variable="reworked",operator="truthy"),then="relink",otherwise="summarize"))
    if variant=="dataflow-init":
        main["state"]["final_links"]=None
elif variant=="agent":
    acts[idx["review"]]["agent"]="checker"   # task review-judgements declares reviewer
    main["actions"]=acts
elif variant=="agent-sub":
    judge["actions"][2]["agent"]="reviewer"
    w("workflows/judge-object.yaml", judge)
elif variant=="contract":
    w("tools/check-refs.yaml", dict(id="check-refs",version="1.0.0",description="x",implementation=f"capability:{CAP}:check-refs",
      input_contract="judge-input",output_contract="object-judgements",side_effect="pure_read",parallel_safe=True,model_visible=False))
w("workflows/multi-object-check.yaml", main)
