# 数字电路设计试验的边界

基准为 [VerilogEval V2 的 specification-to-RTL](https://github.com/NVlabs/verilog-eval/tree/c498220d0a52248f8e3fdffe279075215bde2da6/dataset_spec-to-rtl)。观察到 [参考实现自测](../../engineering/README.md) 中 082、099、141、156 在本机原版环境未通过，故主比较固定在其余 152 题。四题不静默修改，单列说明。此前已接触 146、154 及 156 的细节，146、154 只用于开发。开发集取其余合格题中编号为 5 的倍数者，加 146、154。其余留出。仅收集题目长度、端口、时钟等输入特征来设计共用工具。任务序号、文件名和参考实现不作为智能体输入。公开语料可能进入模型预训练，留出针对策略开发。

- 作者依据完整规格产生 RTL。候选选择、修订、调停等角色只能看规格、前置候选及运行时自行构造的检查结果。外部模型参数保持固定。仅允许本地推理。
- 编译、端口检查、测试输入生成、候选行为比较属于程序可用的操作。原始参考实现、测试平台、验收计数、失败细节对工作流不可见。有限输入下行为一致仅表示未观察到分歧。程序不能从多数票断言功能正确。
- 隔离开发与验收。先在开发集上研究策略，留出部分可先生成与判定策略无关的原始候选并封存，不看验收结果。单独登记锁定的策略、假设、比较组和统计方法后再验收。每题先汇总再比较。模型输入输出、调用、仿真和错误分别计数，区分为研究而穷举的开销与部署某种策略所需的开销。
- 候选方向包括程序按证据委派语义判断、独立设计者之间的分歧定位、原角色修订与独立重做、检查失败后的采纳或回退。考察无交互单智能体、多采样加固定选择、直接复核、仅在分歧时调停，控制候选和验证信息。先建立可比较的干预，再决定是否保留。

## 冻结的初始候选池

每题三名隔离的作者实例，共用本地 Qwen3-4B-Instruct-2507 Q4_K_M 和同一份系统要求。第一份贪心解码，后两份独立抽样（温度 0.8，top-p 0.95，top-k 20），种子为 431000 + 10 × 题号 + 序号（从零开始）。这是同一模型的三个提案，不代表异构模型或三个独立题目。先比较相同输入下的候选，后续各条件对候选的使用、反馈、采纳可以不同。默认不截断输出，用 8192 的模型上下文窗口，若有长度终止则如实计入。没有工具访问，也不把上一名作者的回答传给下一名作者。

本地推理采用 [llama.cpp b13435](https://github.com/ggml-org/llama.cpp/releases/tag/b13435) Linux x64 CPU 版本（归档 SHA256 为 `019514439e3397a7c83686c3529132bfe75787e6fd9893214a1416b84763f045`），[模型版本](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/tree/a06e946bb6b655725eafa393f4a9745d460374c9) 的 `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` 的 SHA256 为 `3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597`。模型、仿真器和运行目录均置于仓库外。硬件、编译选项、并行度和推理引擎版本可能影响输出。使用两个独立终端。

```bash
llama-server --offline --no-webui --host 127.0.0.1 --port 8341 \
  -m "$MODELS/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" -a Qwen3-4B-Instruct-2507-Q4_K_M \
  -t 2 -tb 2 -ngl 0 -np 1 -c 8192 --cache-ram 0 --no-cache-prompt --no-context-shift
```

```bash
uv run --frozen python -m research.authority.rtl.generate "$VERILOG_EVAL" "$OUT" --split dev
uv run --frozen python -m research.authority.rtl.generate "$VERILOG_EVAL" "$OUT" --split holdout
```

实验在 ManySelves 的 DurablePack 中执行，cli_step 创建独立工作目录并记录一次本地推理，BudgetLedger 按角色记令牌及耗时。启用的是通用 CommandAdapter，模型服务仅接收显式给定的消息，没有使用产品接口或外部付费模型。再次运行相同配置复用已完成的步骤。不同配置应另建输出目录。
