# OfferBuddy：选题溯源与逐题定位回放

本次功能位于 `feat/retrieval-replay`，从 `main` 的 `472fbbd` 创建独立 worktree。两个模块均为增强，保留现有选题、面试推进、判题、复盘和报告路径。没有新增 npm 或 Python 依赖。

## 职责、接入与边界

| 模块 | 原有职责与实际依据 | 新增机制 | 关系与状态 | 验收与否定条件 |
|---|---|---|---|---|
| GraphRAG 选题溯源 | 原检索保存项目证据、候选统计、入选参考题与路径；会话 1 有 16 条入选记录，其 ID 与保存题面没有直接关联 | 独立只读接口读取会话；优先本场题面，仅在节点和边两个发布校验和同时一致时补全同版快照题名 | 展示增强，已实现；原检索仍为主线，不重新召回或重排 | 版本不符不得补当前题名；没有证据只显示原始 ID；跨用户 404；不把参考题称为实际提问 |
| 逐题定位回放 | 原复盘管理录音、纯文本转写与结构化点评；原 STT 只返回拼接字符串 | 独立时间转写、片段 ID 定位、原文依据校验、人工修正和一个共享播放器 | 原复盘增强，已实现；原逐字稿和点评仍为主线 | 失败不覆盖有效定位；不写原 transcript/analysis/status；旧版本保存 409；内容变化使旧定位停用 |

既有文件只接入四处：`app/main.py` 注册路由、`models/__init__.py` 注册新增模型、原报告页添加“选题溯源”、原录音详情添加“逐题回放”。核心面试状态机、图快照加载器、检索算法、判题沙箱、生产 Compose/Nginx 配置没有改动。新增本地启动文件独立于生产部署。

### 核心架构入口

| 职责 | 入口 |
|---|---|
| Multi-Agent 创建、规划、追问评分、终评 | `backend/app/services/interviewer_engine/{engine,planning,runtime,report}.py` |
| MG/SG 快照、种子映射、双路召回、重排 | `graph_snapshot.py`、`graph_seed_resolver.py`、`graph_retrieval.py`、`graph_retrieval_runtime.py` |
| 检索证据装配 | `backend/app/services/interviewer_engine/retrieval.py` |
| Trace Graph 候选、命中和真实顺序关系 | `backend/app/services/tg_graph.py` |
| Redis 优先、文件兜底检查点 | `backend/app/services/session_checkpoint.py` |
| 录音与 MCP 实战复盘 | `backend/app/api/minutes.py`、`backend/app/services/mcp_minutes.py` |

TG 候选不等于已实际采用；实际采用才计入相关命中与顺序边。溯源页第一版展示备题参考图证据，不扩展 TG 追问来源分析。

## 本地启动

当前电脑原项目位于相邻 `OfferBuddy` 工作区。其 `fix/local-bootstrap` 分支有六项先前修复：包下载源、密钥 URL-safe 编码、终评超时、操作有效期和 PDF 导出。这些改动没有混进本功能分支。此处本地镜像采用原已验证镜像作底层，只覆盖本次新增模块与注册入口，因此本地体验保留先前修复。纯 `main` 在当前依赖环境的已知问题不归因于本次模块，也不代表此分支已独立修复它们。

需要 Docker Desktop 和已经启动的 `offerbuddy-local-backend-1`；本机已有 `offerbuddy-local-backend`、`offerbuddy-local-frontend-check` 镜像。后者包含与本项目一致的 Node 依赖。以下脚本面向当前本地开发环境，不是通用生产部署脚本。

```powershell
Set-Location C:\Users\zqs\Documents\ChatGPT\agent\OfferBuddy-retrieval-replay
.\deploy\start-extensions.ps1
```

脚本只重建 `offerbuddy-extension-backend`、`offerbuddy-extension-frontend` 两个扩展容器。第一次复制原数据到独立的 `offerbuddy-extension-data` 卷与 SQLite 文件，后续复用副本，不持续同步原库。账号和加密模型设置随本地副本保留，凭据不输出到日志；未把凭据写入仓库。两套服务的后续改动互不回写。

- 原服务：<http://127.0.0.1:8080>
- 新增功能入口：<http://127.0.0.1:3002>
- 原账号登录后的选题溯源：<http://127.0.0.1:3002/report/1/retrieval>
- 原账号的公开语音验收记录：<http://127.0.0.1:3002/minutes/2/replay>
- 后端本地端口：`127.0.0.1:8002`

可用原本地账号登录。另有只存在于独立副本的 `extension-review` 验收账号，供浏览器演示；不保存模型 Key，其会话 2、录音 3 是明确标识的验收副本。不要把验收样本成绩当作个人能力评估。

分段识别复用 faster-whisper。当前本地验收使用 `tiny`，模型文件位于独立卷 `/app/data/whisper-tiny`。首次安装需要网络；中文实战可以设置 `-WhisperModel small` 并准备对应模型，计算耗时与准确率需另测。语音测试素材来自 OpenAI Whisper 仓库的 `tests/jfk.flac`，模型来自 `Systran/faster-whisper-tiny`；下载文件均不进 Git。

## 数据与接口契约

| 接口 | 行为 |
|---|---|
| `GET /api/interview/session/{id}/retrieval` | 只读已保存诊断，验证会话所有权；不调用模型 |
| `GET /api/minutes/recordings/{id}/replay` | 返回时间片段、问题、映射、版本、原内容指纹及过期状态 |
| `POST .../replay/transcribe` | 生成当前音频时间片段，成功才清除旧映射；不改原转写稿 |
| `POST .../replay/align` | 模型返回起止片段 ID 与逐字依据，后端派生时间值；保留当前有效人工结果 |
| `PUT .../replay/links/{qa_index}` | 手动选择连续片段范围，保存为人工修正 |
| `DELETE .../replay/links/{qa_index}` | 重置这一题的定位，之后可重新自动定位 |

修改请求同时携带 `expected_version` 与 `expected_revision`。前者是新增表的乐观锁版本，后者对音频身份、原逐字稿和分析内容生成 SHA-256 指纹。DELETE 通过查询参数传递；其余通过 JSON body 传递。版本冲突返回 409 并提示刷新。长任务在识别/模型调用期间释放事务，结束后重新验证版本与来源。

音频身份依据受控上传路径下的文件名、大小和纳秒 mtime，不是全文件内容散列；标准上传与替换会使它变化。刻意保留全部元数据的文件原地修改不在这一身份检测的保证范围内。

新增 `recording_replays` 表通过唯一 `recording_id` 关联原录音。ORM 删除级联与数据库外键级联保留原有删除功能。停用代码时保留新表即可，原表没有新增字段。首次上线由现有 `Base.metadata.create_all` 创建新表；不支持依靠该调用更新已经存在的旧版扩展表。

自动定位最多接收 12 万字符材料，超出时提示手动定位；没有增加后台队列、分块推断或自动重试。模型调用使用现有用户配置，单次超时 90 秒，关闭 SDK 与 JSON 层重试。模型返回的索引必须有效且不重复，依据必须是选中范围内的逐字子串；不确定时允许省略。通过这些约束能阻止越界与捏造时间，不能证明语义定位一定正确。人工校正仍是必要能力。

用量复用 `LLMUsage`，包括模型已返回、但后续定位校验失败的用量。没有收到 provider usage 的网络失败无法从响应中推算 Token；服务商账单是计费依据。自定义价格缺失时显示的 0 元不代表免费。

## 功能验收步骤

1. 使用原本地账号登录新增入口，打开报告 1 的“选题溯源”。切换两个项目，检查 278/20 候选统计、各 8 道参考题，展开证据和关系方向，试通道筛选与题目搜索。
2. 打开公开语音验收记录。点击“生成时间片段”，再点“AI 定位问题”；该按钮会使用当前账号的模型设置和用量。缺少音频或模型设置时应显示可理解的错误。
3. 点击问题，再点“播放本题”。片段高亮应随播放器时间变化；到范围末尾暂停；启用单题循环后回到起点继续。切题后应停止旧范围播放并关闭循环。
4. 选择起止片段并保存，刷新后应仍显示“人工修正”。再次 AI 定位不得覆盖有效人工修正。点“重置定位”后该题应显示未定位。
5. 在另一个页面修改原逐字稿或点评，再回到旧页面保存；应收到 409 并刷新。旧映射标为过期并停用；音频变更后必须重新生成时间片段。
6. 无音频的历史文本记录继续使用原文本复盘；直接进入新增页也能查看点评并说明无法播放。原录音详情和原转写按钮保留。

浏览器实际检查了 CSS 视口 375、768、1440 像素：沿用原 AppShell、Card/Badge 和移动导航；未发现横向溢出，窄屏使用逐字稿/点评按钮切换。没有新增 UI 框架。静态演示构建使用标记清楚的固定样例，没有伪造可播放音频或真实接口结果。

## 回归检查与复现

```powershell
# 不调用外部模型的隔离契约测试（14 项）。
docker run --rm -e DATABASE_URL=sqlite:////tmp/extensions-check.db `
  -e JWT_SECRET=extension-check-secret-of-32-characters `
  offerbuddy-extension-backend python -m unittest discover -s checks -v

# 真实 STT + 当前本地用户模型；只允许独立验收数据库。
docker exec -e EXTENSION_ACCEPTANCE=1 offerbuddy-extension-backend `
  python -m checks.verify_local_extensions

# 真实完整主流程 smoke，额外产生模型用量，创建一场新练习。
docker exec -e EXTENSION_ACCEPTANCE=1 offerbuddy-extension-backend `
  python -m checks.verify_local_main_flow
```

| 检查 | 实测范围与证据 |
|---|---|
| 选题溯源 | 既有会话 1，2 项目、16 题，两个发布散列匹配，题名均来自同版本快照 |
| 契约测试 | 鉴权、跨用户、快照不符、缺失历史字段、无效时间、逐字依据、人工保护、失败不覆盖、过期、并发版本、原删除级联、无音频、长任务内容变化 |
| 真实语音与模型 | JFK 11 秒公开演讲，识别范围 0.20–10.38 秒，2 条问题映射，人工保存、409、鉴权音频读取通过；原稿、点评和状态保持一致 |
| 原接口 | 原 88 条 HTTP 路径全部保留，新增 5 条路径；原会话/报告/历史/文本复盘读取及 PDF/DOCX 导出通过 |
| 新建完整面试 | 独立副本会话 3；内置虚拟简历，4 道主问、2 次项目追问，6 轮作答；部分题用“跳过”检查推进，算法题 maximum-subarray 使用可信内置参考代码，100 组对拍通过、Accepted；终评 success，保留 16 条溯源记录 |
| 检查点与恢复 | 会话 3 WebSocket 认证快照与 resync 通过，FINISHED、checkpoint_seq=6；独立临时 Redis key 读写与 TTL 校验通过，随后移除临时 key |
| 前端 | `npm run typecheck`、正常生产构建、`NEXT_PUBLIC_DEMO_MODE=1 NEXT_PUBLIC_BASE_PATH=/OfferBuddy npm run build`；实际浏览器播放、循环、切题暂停、人工保存、手机和平板布局 |
| 主干改动边界 | 核心状态机、GraphRAG 加载/检索、判题沙箱、原生产部署配置 diff 为空；原工作区六项本地修复保留 |

证据输出在独立数据卷的 `extensions-acceptance.json`、`extensions-main-flow.json`，本地副本位于已忽略的 `output/`。公开语音样本只有一个转写片段，因此两条映射都落在相同片段；它验证了可播放链路与原文约束，不能给出中文真实面试的逐题定位准确率、毫秒误差或长音频吞吐。应在有授权的中文面试录音与人工标注上另行评估正确/错误/未定位比例及起止误差。未声称已测得效果提升百分比。

本地判题 smoke 使用可信内置参考代码和开发模式判题器，不能代替生产 Docker 沙箱隔离验收。外部 MCP OAuth/同步没有进行新增实连验收。主流程新一轮运行的最终结果以 JSON 证据为准，不能从构建成功推导“100% 无回归”。

最终重启后的真实链路复测：11 秒公开样本时间转写 2.302 秒、模型定位 5.226 秒，输入 285/output 134 Token；这是单次短样本结果，包含模型首次装载等运行条件差异，未报告百分比提升。更早热启动测得 1.091/7.256 秒。新面试的算法提交连同模型评审耗时 158.61 秒、最后一题连同终评 102.19 秒，过程中出现服务商重试；这些属于原主流程和外部服务运行表现，未通过修改超时或跳过算法伪装稳定。

## 回退

```powershell
docker stop offerbuddy-extension-frontend offerbuddy-extension-backend
```

继续使用原 8080 服务即可。该操作保留独立卷、历史原服务和原工作区修改。后续合并时，扩展与六项运行前置修复分别审查；不要删除历史数据表或以重置工作区方式回退。

## 面试讲述与五个深度追问

项目表述可写：“为 OfferBuddy 增加 GraphRAG 选题证据查询及录音逐题回放；通过同版本图快照校验还原参考题路径，采用时间片段 ID 与原文依据约束模型定位，并用双版本校验保护人工校正及历史报告。完成接口回归、前端双构建与真实语音/模型链路验收。”不要把 11 秒样本耗时写成面试长音频性能。

1. **为什么没有直接改检索链路记录更多信息？** 已有 `retrieval_diagnostics` 足以支持第一版。只读投影减少对主流程的耦合；缺字段明确展示，后续只有确切展示需求才扩展生产契约。选题参考与真正口语提问是两个不同对象。
2. **历史题名如何避免被新题库污染？** 优先会话保存的题面；只有节点和边两个发布校验和同时匹配才读同版图名称，并标明来源。版本不符展示 ID 和已保存路径；不重新检索并冒充历史。
3. **为什么让模型返回片段 ID，而不是时间？** 时间来自 STT 的可验证片段。模型只负责语义关联；后端验证索引、连续范围、重复项和逐字依据，然后派生起止秒数。代价是精度受分段粒度限制；语义不确定允许未定位并提供人工修正。
4. **多页面操作、慢模型调用如何避免覆盖人工结果？** 独立表乐观锁防止两个写者丢失更新，原内容指纹阻止旧页面按旧题号写新点评。长任务调用期间不持有事务，保存前重新验证；冲突返回 409。有效人工结果在自动定位时受保护，显式重置或重新转写才改变它。
5. **怎样证明没有破坏主流程，又如何说明测试边界？** 四个既有接入点以外均为新增文件，核心文件 diff 为空；测试校验接口保留、原字段不被写入、删除级联、报告导出与真实主流程。公开短音频与开发判题验证工程集成，不能冒充中文长面试准确率或生产隔离证明；真实失败与耗时如实保留。
