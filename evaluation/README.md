# OfferBuddy 独立评测补充

关系：新增独立评测模块；不替换任何线上功能。当前主线仍为 `feat/retrieval-replay` 的已验证服务，此目录在 `feat/local-evaluation` worktree 中独立开发。应用源码、接口、模型配置和生产部署文件均不修改。

## 问题与证据

原项目具备图检索、种子解析、重排、TG 和来源事件，却没有配套的相关题标注集、向量检索基线和跨会话复用评测。此前只有两个项目的功能验收，不能得出普遍的召回提升与复用率。

本模块补充可冻结的数据、真正的向量基线、匿名标注包、模型辅助标注与人工复核入口，以及调用原有状态机的 TG 受控会话。状态是“实现与小样本链路验证”，不是“已经证明更优”。

| 内容 | 已补充机制 | 采用/否定条件 |
|---|---|---|
| 检索材料 | 24 个独立虚拟项目、12 个家族、每项目 3 个焦点，共 72 查询；8 项目开发、16 项目测试，家族不交叉 | 项目内容与查询在检索前冻结；测试集不参与调参；同项目变体不能当独立简历 |
| 向量基线 | 固定版本 `Xenova/bge-small-zh-v1.5` int8 ONNX；CLS+L2、精确余弦；只编码题面，查询为项目文本+同一 focus | 不读取图标签、关系或标注；模型 revision、文件 SHA-256、实际语料散列写入 manifest |
| 图路径 | 原 `GraphRetrievalRuntime`，原模型种子解析、双路召回与 LLM 重排；固定 seed、相同 Java 岗位边界、无目标企业 | 与纯向量的比较是两条完整路径，不把收益单独归因于 BFS；额外图结构与模型成本必须披露；规则兜底与失败不混入主比较 |
| 标注 | 两路各 Top-20 的并集加 10 条随机题，打乱候选 ID；不提供来源、排名、路径；grade 0/1/2 和理由 | 标注缺项、重复或无效时拒绝计分；模型标注不等于人工金标；人工复核必须逐行确认 |
| TG 样本 | 12 场历史积累+24 场测试，每场一个主问与预先写好的回答；调用原 `handle_answer`，保留当前新链与历史链竞争 | 只计原引擎实际 applied 且来源指向预先存在并展示的历史 TG ID；当前生成别名即使内容相同也不算历史采用 |

需要的新增依赖只有下载的评测模型文件。`numpy/onnxruntime/tokenizers` 已在本机后端镜像中；不改 `backend/requirements.txt`。所有模型调用使用当前隔离副本账号设置，用量记入已有 `LLMUsage`；不导出凭据。

## 数据边界与指标

题库原发布有 23,013 道题目。本轮固定 Java 后端岗位，再按与运行层一致的内容规则去重，预跑实际共同语料为 **7,080 题**。两路检索都在相同岗位边界内；不把 23,013 写成这次向量索引的实际题数。

相关性范围由项目职责预先编写，图关系不参与 ground truth。打分时优先检查是否贴合业务约束与明确技术机制，不能因为题目提到 Redis 就一律算直接相关。

首版标注只覆盖候选池，因此输出：

- `precision@5/10`：Top-K 中 grade=2 的数量/K；缺少 K 条不会缩小分母。
- `pooled_recall@5/10`：Top-K 中 grade=2 数量/整个已标注候选池中 grade=2 数量。
- `pooled_ndcg@5/10`：gain=2^grade-1，理想排序基于同一已标注候选池。

**以上 pooled recall 不能叫全题库 Recall@K。** 获得后者需要针对每个查询建立足够完整的、独立核查的相关题集合。这里没有用图关系制造“完整金标”。完整召回评测、更多方法的深池扩展及人工标签需要另行完成。分数按项目先平均，再跨项目平均，不把同项目 3 个查询当 3 份独立简历。

自动标注结果固定标记 `model_assisted_unreviewed_provisional`。当前种子解析、重排和自动标注沿用同一服务商模型，存在裁判偏好，不能伪装成独立模型或人工标注。`review.py` 导出不带检索方法的 CSV，实际人工逐行复核后填写 `reviewed=yes`，提供 reviewer/notes 才可导入为人工复核标签；不能由脚本自动将这些列改为通过。

TG 计分口径为：

```text
历史实际复用率 = 实际采用历史 TG ID 的追问轮数 / 全部实际采用的追问轮数
```

分母不包括没有发生追问的主问，同时报告测试会话数和实际追问数。分母为 0 返回 null。按 `same_project`、`transfer_project` 分层报告；同项目与相邻业务迁移不能混称未见领域泛化。历史期生成的候选允许尚未命中，保留原系统的冷启动行为，但会在 manifest 明确说明；不能把它们全称为已验证高质量经验。

历史积累先于全部测试。每场测试使用冻结历史文件的独立副本，测试间不学习；当前链先后生成边界和传入状态完整保存。仅展示旧节点、模型建议但被引擎拒绝的追问、当前生成节点均不计复用。来源是模型自报加引擎校验，仍需对照保存的状态与实际问题复核语义归因。

这是一主问的受控决策评测，不是完整面试，更不是用户真人面试。它也没有证明减少生成成本：当前生成链仍被执行，若要评价成本需另设不生成当前链的实验，不能从复用率直接推出降本。

## 当前电脑运行

依赖已运行的 `offerbuddy-extension-backend` 隔离服务和原有本地镜像；不停止原服务、不使用 live TG。输出仅在该 worktree 忽略的 `output/`。用量会记在隔离副本的账号 2；它仍会通过用户的真实服务商消耗 API Token。

```powershell
Set-Location C:\Users\zqs\Documents\ChatGPT\agent\OfferBuddy-evaluation

# 不调用模型的契约测试。
.\evaluation\run-local.ps1 -Task test

# 冻结样本。目标存在会报错，避免覆盖已有数据。
.\evaluation\run-local.ps1 -Task prepare

# 若本地已有下载模型，跳过此步。使用当前网络设置即可。
.\evaluation\download-model.ps1 -Destination .\output\bge-small-zh

# 只跑开发集 1 查询，先验证链路。
.\evaluation\run-local.ps1 -Task retrieval-pilot
.\evaluation\run-local.ps1 -Task annotate-pilot
.\evaluation\run-local.ps1 -Task score-pilot
.\evaluation\run-local.ps1 -Task export-pilot

# 全部 48 条测试查询。与模型标注、人工复核分别执行。
.\evaluation\run-local.ps1 -Task retrieval-test

# 先用 cache 家族做 1 历史+2 测试会话；全量为 12+24。
.\evaluation\run-local.ps1 -Task tg-pilot
.\evaluation\run-local.ps1 -Task tg-full
```

固定输出目录已存在时，脚本会拒绝覆盖。显式重跑应使用命令行模块的 `--out` 指定新目录，保留首次失败记录；不删除失败文件后伪装首次成功。下列原生入口适用于已经配置 `PYTHONPATH` 包含 backend、且依赖与密钥配置可用的环境；本机推荐用上述 Docker 包装脚本。

```text
python -m evaluation.prepare --out 新目录
python -m evaluation.retrieval run --prepared 样本目录 --model 模型目录 --out 运行目录 --user-id 2 --split test
python -m evaluation.retrieval annotate --run 运行目录 --out 模型标注目录 --user-id 2
python -m evaluation.review export --run 运行目录 --labels 模型标注目录 --out 匿名复核.csv
python -m evaluation.review import --run 运行目录 --csv 已复核.csv --out 人工复核目录 --reviewer 实际复核者 --notes 实际复核说明
python -m evaluation.scoring --run 运行目录 --labels 人工复核目录 --out 新结果.json
python -m evaluation.tg --prepared 样本目录 --out TG新目录 --user-id 2
```

## 验证与回退

契约测试覆盖项目分组不泄漏、历史先于测试、文件不覆盖、指标分母、缺标注拒绝计分、自动标签状态、展示不计复用及当前节点排除。向量预跑确认真实模型加载与索引、两路候选及匿名标注包，不用 fake 向量证明基线可用。完整基准的数值结论需以完整运行及标签状态为准。

回退只需停止评测容器并保留结果；没有改动应用主流程，因此无需切换线上算法或删除历史 TG。此分支新增文件均位于 `evaluation/`，不改历史扩展分支。

## 本轮实际预跑记录

样本已冻结到 `output/prepared-v1/`：24 项目/72 查询，8 开发项目与 16 测试项目；TG 为 12 历史积累+24 后续测试的输入材料。**准备了输入不等于已运行全部样本**。

本轮只执行开发集 1 条查询验证链路，不查看全量测试结果来调方法：

- `output/retrieval-dev-pilot-v1/`：共同语料 7,080 题，真实 BGE int8 索引 7,080×512；索引构建约 12.88 秒。图路径实际种子解析、LLM 重排成功，保留 20 题；向量路径也返回 20 题。
- `output/labels-dev-pilot-v1/`：两路并集加随机负例共 50 候选，模型辅助标注 50/50、错误 0。没有冒称人工复核或完整语料金标。
- `output/review-dev-pilot-v1.csv`：不含检索来源与排名的逐条复核表，`reviewed` 留空。
- `output/score-dev-pilot-v2.json`：通过冻结查询与候选散列校验后计分，状态为 `model_assisted_unreviewed_provisional`。只有一条开发查询，不用于正式提升百分比。

TG 的 `output/tg-cache-pilot-v1/`、`v2/` 均在首轮种子解析时发生 `APIConnectionError`，未生成有效会话，失败容器日志保留。第三次明确重跑 `output/tg-cache-pilot-v3/` 完成：

- 历史积累 1 场，生成 6 节点、实际触发 1 次；历史期当前生成追问不算历史复用。
- 同项目后续测试 1 场，实际追问 1 次，采用历史 TG ID 1 次。
- 同家族另一个项目测试 1 场，实际追问 1 次，采用当前链，历史 TG ID 0 次。
- 算术汇总是 1/2=50%，但这只是 **2 场、一主问的受控预跑**，不能写成系统稳定历史复用率。测试之间不累计学习，不通过挑选最好重试提高指标。前两次失败和第三次成功均保留。

评测契约测试 8 项通过。最终实现对 TG 未完成运行增加 `failure.json` 标记；原先两个失败目录发生在增加此标记之前，因此以容器退出码和日志为证，不事后改写它们。

接下来若要形成简历可引用结果：完整运行冻结测试查询及其标签复核；完整执行 TG 12+24 样本，报告同项目与迁移项目分层、失败情况和分母。若坚持“全题库 Recall@K”，仍须补完整相关题判断，不能把当前 pooled recall 改名。

## 正式运行补充（协议 v2）

冻结口径见 `evaluation/PROTOCOL.md`。开发样本已逐条做 AI 工程复核，修订 4/50 个等级，保存至 `output/development-review-v2/`；不伪装成人类金标。正式标签先盲标、再独立盲态 AI 复核，分歧仲裁。复核仍是同配置模型，报告注明相关偏差；初标分数与复核分数均保留。未复核标签不获得人工/AI复核状态。

耗时入口：

```text
python -m evaluation.latency prepare --out /results/latency-inputs-v1
python -m evaluation.latency run --inputs /results/latency-inputs-v1 --out /results/latency-run-v1 --user-id 2
python -m evaluation.latency analyse --run /results/latency-run-v1 --out /results/latency-analysis-v2.json
```

该测量只用既有会话 1、3 的虚拟简历练习问答；exact history boundary 重建后剔除未来对话。6 组输入×3 次配对，串并行顺序交替，加1预热；请求 timeout90秒、两层自动重试均关闭。测量中不启动其他本项目模型任务。记录原始成功、失败、输出与 Token；配对失败不重跑挑结果。`analyse` 只从原始结果重新计算统计，分组 bootstrap 保留每组有效配对数量，与总体配对均值比估计量一致；先前 summary 保留。

正式流程（先等待已启动的计时容器正常结束，再按序运行；耗时阶段尚未开始时请先启动上面的测量）：

```powershell
.\evaluation\formal-suite.ps1 -LatencyContainer offerbuddy-eval-latency-v1
```

此脚本执行 `retrieval-test → annotate-test → review-test → score-test → tg-full → tg-review → report`。它们也可通过 `run-local.ps1 -Task 对应任务` 单独运行。任务有依赖，不能跳过前项成功条件；已生成正式 score/report 再运行会拒绝覆盖。

正式检索与 TG 使用 `RecordedModel`，按 provider/model/完整提示词散列记录每次尝试，单步骤最多三次显式尝试并保留失败。续跑重放已成功步骤，不把重试当新样本；这个适配器**不用于耗时测量**。独立评测增强只限 `evaluation/`，不改应用 LLM 客户端。检索结果逐查询留档；TG 每会话独立临时图，成功历史会话才提交到历史快照，测试间不学习。

`scoring.py` 在完整48查询、候选包散列、标签一一对应检查后计分。图失败或规则兜底在整体指标中按空结果处理，并列出失败ID；报告另给成功部分条件指标，避免用成功样本掩盖整体失败。没有相关题的查询，pooled Recall/nDCG为null，并报告各指标有定义的查询数。项目级配对bootstrap区间采用固定随机种子。

`tg_review.py` 审核原始历史采用事件的触发证据与问题核心约束是否相符，原始计数与 AI 支持计数并列；模型判断不能称为人工复核。排除cache开发接触家族的结果另列。

正式报告写入 `output/formal-report-v1/{REPORT.md,RESUME.md,results.json}`，报告生成前检查18配对、48查询、12+24会话与复核结果是否齐全。未满足这些条件不能将目标标记完成或用预跑数字替代。

## 完整运行结果（2026-12-24）

本轮正式流水线已正常退出，完整原始产物保留在 `output/`。最终阅读 `output/formal-report-v2/REPORT.md`、`RESUME.md` 与 `results.json`；v1 保留。v2 仅补充解释和简历措辞，未重跑模型或修改冻结方法。

- 开发50候选完成AI工程复核，修订4个等级；正式48查询、2372候选完成两轮盲态AI标注和分歧仲裁。一致率95.45%，108个分歧、68个初始等级改动；不是人工金标。
- 耗时18配对中17有效、1失败，追问决策与评分阶段均值24.798s降至14.673s，降低40.83%，输入分组bootstrap 95%区间9.22%～65.94%。一个输入组并行更慢，逐组结果保留。
- 16虚拟项目、48查询：GraphRAG/BGE向量候选池nDCG@10为0.7324/0.4942，相对提升48.22%；3项目退化。Precision@10为0.1958/0.1208，其差值区间跨零。候选池Recall@10为0.5185/0.2631，仅42查询有定义且差值区间跨零；不写全语料Recall提升结论。
- 12历史积累+24后续单主问测试全部成功。70个冻结历史节点；24测试均提供历史候选，11次实际追问中历史ID采用0次。同项目0/6、跨项目0/5，排除cache开发接触家族为0/9。5次当前链内容与历史重合，按规则不计历史采用；没有正例，因此没有触发额外模型语义审查。
- 检索/TG原始调用尝试197次、失败1次（显式重试记录保留）；耗时失败配对单独保留。Token逐阶段见报告，自定义服务商价格未知。

原始目录：`latency-run-v1`、`latency-analysis-v2.json`、`retrieval-test-v1`、`labels-test-v1`、`ai-reviewed-test-v1`、`score-test-v1.json`、`tg-full-v1`、`tg-reviewed-v1`。协议见 `PROTOCOL.md`，数据/图谱/模型散列见最终 `results.json`。产物含虚拟问答，不含API Key，输出目录不提交到Git。

简历可使用阶段耗时和限定评测范围的nDCG数字；TG保留存储、召回及事件归因的功能描述，本轮没有验证正向历史复用或减少生成成本。后续改进需另设候选与新验证集，不改写本轮结果。

## TG来源补充验证（候选，2026-12-24）

后续按 `TG_SOURCE_PROTOCOL.md` 在独立分支补充历史来源说明和同等匹配时优先已有候选的提示词，保持原引擎、当前链竞争与ID校验。实现只位于评测模块，未修改在线应用。2份旧回答开发检查保留在 `output/tg-source-dev-v1`，不并入正式比例。

24份新增回答在原已接触项目上下文上做AB/BA配对。48事件及48审查完整；原提示词22次追问、1原始历史采用、0来源核验通过；候选20次追问、7原始采用、6来源核验通过（30%）。其中5次也通过质量核验，追加联合诊断为5/20=25%，同项目5/10、迁移0/10。原0/11保留。

候选有1场连续三次APIConnectionError终止，原提示词无失败，未通过冻结的可靠性验收，因此保持候选，不宣称已成为主线。复用比例只用于限定范围的候选实验描述，不能填写成当前产品的无条件成果，也不证明节省生成成本。

复现入口：`./evaluation/run-tg-source.ps1`（目标存在时只重放成功步骤，不覆盖结果）。计数核验：`python -m evaluation.tg_source_report --run /results/tg-source-confirm-v1 --out /results/一个新报告目录`。最新完整报告与可用文案见 `output/tg-source-report-v2/{REPORT.md,RESUME.md,results.json}`，v1保留；输入、调用与审查见 `output/tg-source-confirm-v1`。
