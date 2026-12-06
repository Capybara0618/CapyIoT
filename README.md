# CapyIoT

面向园区视频监控设备的运维平台，覆盖 IPC、NVR 和交换机的安全接入、状态与故障监控、人工派工、维修和独立验收。模拟器实现协议与故障场景，不处理视频画面，不远程控制设备，也不能替代实体硬件的兼容与现场验收。

当前部署包含设备、故障、工单、平台和 AI 运维五个业务服务，以及 Gateway、device-ingestion，共七个后端应用。2026-11-27 已完成统一构建与功能验收、已有库升级和恢复演练，并切换本地体验环境。真实 DeepSeek 的查询、人工确认建单和维修验收闭环已联调；小规模延迟与消息恢复基线已实测，未约定生产容量 SLA，不将本机基线作为生产容量结论。

设备连接状态、运行模式、数据新鲜度和健康状态分别展示。在线不代表录像正常；关联线索不自动确认根因或创建工单，工单验收通过也不自动关闭故障。AI 仅使用受控查询工具及待人工确认的草稿，确认后由持久化 Dispatcher 调用工单服务，同一命令重试保留原幂等键。

## 部署文件

运维主管的网页导航为工作台、设备监控、异常处理、维修工单、AI 运维助手。异常处理由故障服务统一分页查询独立设备异常与关联故障，设备现况与人工处理阶段分开展示。主管可从同一入口确认派修或记录“无需派修”；无需派修保留设备异常与处置依据，不代表设备恢复。派修采用原操作标识恢复与幂等重试，维修完成后仍由独立人员验收。

升级需同时部署故障、工单、设备、Gateway 与前端，并执行各自 Flyway 迁移。新增 `NO_DISPATCH` 状态与来源准备记录后，不可直接回滚到不识别该状态的旧应用；先备份业务库，保留完整的迁移和操作日志。AI 查询状态契约同步升级，真实模型联调需单独配置和授权。

使用独立的 `compose.microservices.yml`，必须显式指定目标文件与项目。旧默认 Compose、Core Maven/运行模块和临时桥接接口已删除，旧阶段启动脚本明确退役。默认状态关闭消费、扫描、领域 Outbox 和 Agent 派发；前端入口和设备接入需要单独启用的 profile。所有新服务调用使用固定 HTTPS 地址、内部 CA 和独立 RSA 服务身份，人类、设备、工单确认委托的密钥分别管理。工单确认委托仅接受 `capyiot-workflow`，没有可重新启用的旧 audience 窗口。

数据库账号分别限定到 `device_db`、`alarm_db`、`workflow_db`、`platform_db`、`agent_db`。Gateway 和 ingestion 不持有业务库凭据，Agent 只有自身库权限。Java 服务由各自 Flyway 管理本库，Agent 使用 Alembic；应用不生成替代签名密钥，不执行 Flyway clean。

准备 Docker/Compose、Python 3.12、uv；统一源码验证还需要 JDK 21、Maven Wrapper、Node.js 24。以下命令是部署和验收的操作示例，项目名、端口与本地路径需按目标环境显式选择。

## 全新隔离环境

先安装锁定的 Python 依赖并创建本地 bundle：

```sh
uv sync --project agent-service --locked
uv run --project agent-service --no-sync python scripts/init_microservices.py --project capyiot-ms-verify-local --bundle var/bundles/capyiot-ms-verify-local --mode fresh --model-mode offline
```

初始化只写忽略的 `var/`，不启动容器，不访问数据库。它创建独立服务 JWK、TLS 证书、账号凭据和非敏感 `deployment.env`；重复运行保留原文件，已有文件缺失或变化时拒绝静默替换。bundle 目录限制宿主机访问；供非 root 容器读取的单个 Secret 文件只读挂载，各容器只挂载自己需要的文件。CA 私钥从不挂载进容器。

非敏感配置格式见 `.env.microservices.example`，不能直接将示例当作已经初始化的配置。默认网页端口为 28088/28443，MQTTS 为 28883，与原体验环境分开；可在本地 `deployment.env` 调整端口。项目、物理数据卷前缀、模型模式与 bundle 绑定，不能临时换成其他环境。

离线模式必须同时使用 `infra/compose.microservices-test.yml`。它只替代模型提供方，应用之间仍校验真实 TLS 和服务身份。构建镜像不会启动业务：

```sh
docker compose --project-directory . -p capyiot-ms-verify-local --env-file var/bundles/capyiot-ms-verify-local/deployment.env -f compose.microservices.yml -f infra/compose.microservices-test.yml --profile public --profile ingress --profile simulation build
python scripts/microservices_control.py preflight --project capyiot-ms-verify-local --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-local/deployment.env --report-dir var/rollouts/native-local
python scripts/microservices_control.py start-passive --project capyiot-ms-verify-local --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-local/deployment.env --report-dir var/rollouts/native-local --execute
python scripts/microservices_control.py activate --project capyiot-ms-verify-local --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-local/deployment.env --report-dir var/rollouts/native-local --execute
```

`start-passive` 要求全新的项目和数据卷，启动迁移和后台任务关闭的应用。`activate` 检查候选镜像 ID、代码提交与单写者状态，再通过单独的 `active.env` 开启原逻辑消费者、扫描、Outbox、派发和入口。shell 中残留的 Compose 项目、文件和 writer 环境变量不能覆盖工具选择的目标。中途失败不自动重试激活或启动旧写入者，应先查看本地状态文件。

入口为 `http://localhost:28088` 和 `https://localhost:28443`；HTTPS/MQTTS 客户端信任 bundle 中的 `pki/edge/ca.pem`，不要关闭证书验证。内部服务端口不直接发布到宿主机，Gateway 的独立 HTTP 管理端口只在容器网络使用。所有数据卷保留，工具不执行 `down -v`。

初始账号：`admin` 管理账号与授权；`supervisor` 负责设备监控、异常处理、派修及独立验收；`repairer` 处理分派维修任务。前两个使用本地 `secrets/demo-admin-password`，维修账号使用 `secrets/demo-operator-password`；服务端只读取哈希，全新环境生成随机密码。升级保留密码和历史身份，将原运维人员按原区域范围迁为主管，撤销旧验收角色并交接未完工单；所有旧 Session 失效，需要重新登录。旧验收账号无其他有效授权时，完成交接后停用。维修与验收必须由不同用户执行，包括兼任角色的账号。

真实模型模式使用 `--model-mode real`，从本地显式提供的环境读取 `DEEPSEEK_API_KEY`、`DEEPSEEK_MODEL` 和可选 `DEEPSEEK_BASE_URL`；升级时也可从指定的原配置文件导入。密钥写入本地 Secret 文件，不能发到聊天或提交 Git。真实模式不添加离线覆盖文件，也不会自动调用模型生成验收答案。

仅升级导入与受控回退工具仍识别原 Core 容器名和旧稳定指纹配置；这些代码不构建或发布 Core，也不向它发业务请求。历史 Kafka group 名、信封 producer、原预约回执恢复和只读历史查询保留，用于接续原位点和数据，不代表保留旧写入者。

## 已有数据接管

本流程适用于保留的旧 Core Compose 环境向候选服务接管。原应用、镜像、数据卷和 key 卷不得删除。先创建独立候选 bundle，并显式选择原项目、原物理卷前缀、配置与 TLS 目录，例如：

```sh
uv run --project agent-service --no-sync python scripts/init_microservices.py --project capyiot-native --bundle var/bundles/capyiot-native --mode upgrade --source-project capyiot --volume-prefix capyiot --legacy-env .env --legacy-tls var/tls --model-mode real
```

初始化只读导出原 Gateway、设备、Agent 三个签名 ring，保留原 kid、公钥重叠、密码、命令指纹和边缘 CA。不能因为文件缺失就给已有业务签发新身份；自动导出无法定位原容器时，用 `--import-keys` 指定安全导出的三个原文件。已有账号或原指纹缺失时停止，不 ALTER USER、不重新播种已有平台账号。升级模式关闭平台 bootstrap。

在候选 `deployment.env` 中选择正式入口端口；需要继续使用原 URL 时，填入原 8088/8443/8883，只有旧入口冻结后才开放。构建使用与全新环境相同的显式 Compose 参数，真实模型模式去掉离线覆盖文件。然后用相同的候选目标参数，按顺序调用控制工具：

1. `preflight`：检查四个物理数据卷、原签名 ring、命令指纹、五库账号权限与配置；不修改数据库。
2. `freeze --execute`：先停原前端、网关、模拟器、Agent、接入和 Broker，再停业务写入者，保留 Kafka 积压、消费组及 Inbox 身份。
3. `snapshot --execute`：在冻结状态生成同一次五库事务快照、逐表计数与完整校验、迁移版本、Outbox/Inbox/未决操作摘要、Kafka 消费位点/日志边界/Topic 配置、原容器与镜像基线，以及受保护的 key/证书副本。报告目录权限受限，SQL 和原始记录不能上传 Git。
4. `start-passive --execute`：停止原基础容器，保留物理卷；冷拷贝停止后的 Kafka 数据，再启动候选迁移与被动应用。检查没有其他容器同时挂载权威数据卷，并核对 Broker 重启后的原位点。原消费者组名字保持不变，不从 earliest 另建组补救。
5. 在隔离项目恢复 `baseline`，取得匹配 SQL 摘要的 `restore-proof.json` 后，审查被动状态与候选运行基线。
6. `activate --restore-proof <匹配的恢复证明> --execute`：显式开启新单写者与路由。旧写入者保持停止；只有这一目标可接收新业务。完成统一验收后再决定保留与退出旧交付物。

所有动作必须显式提供 `--project`、`--compose-file`、`--env-file`、`--report-dir`；同一次接管共用报告目录。`--execute` 仅授权该次所选动作。工具记录每步状态和镜像 ID，发生未知结果时保留冻结状态，不进行自动回滚。

## 恢复与回退

隔离恢复使用另一个未使用的 `capyiot-ms-verify-*` 项目、全新 bundle 和卷。只启动该项目的 MySQL，将五库整体恢复并核对表校验、计数和迁移；不启动恢复库的业务写入者：

```sh
python scripts/microservices_control.py restore-rehearsal --project capyiot-ms-verify-restore --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-restore/deployment.env --report-dir var/verification/restore-01 --backup-dir var/rollouts/native/baseline --execute
```

此命令会重建所选隔离目标的五个 Schema，必须使用独立、未使用的恢复目标。备份摘要不匹配、目标已有容器或卷、缺少 Schema 校验时拒绝继续。

尚未激活新写入者时，可对原接管记录调用 `rollback --restore-proof <匹配的证明文件> --execute`。工具停止候选，核对 Kafka 原位点与日志边界、原镜像与容器，完整恢复原五库后停在 `SOURCE_RESTORED_STOPPED`。检查恢复结果，再用同目标的 `resume-source --execute` 恢复原来运行的服务；模拟器另行显式重连。迁移产生的表也需整体恢复，不能只改 Flyway 版本号或重新启动旧镜像。

只要激活可能发生过，即使激活命令失败，也禁止自动执行上述旧代码回退。应调用 `freeze-active`、`snapshot-active` 保存新数据和未决状态，在独立项目恢复并核对新旧业务记录、确认、Outbox 与预约，再决定向前修复或经过审查的数据回迁。不能用旧 SQL 覆盖已接受的新写入，不能用 TTL、404 或缺少工单推断预约已释放。Kafka 冷副本和位点用于完整恢复、比对与定位，工具没有 offset-reset 操作；超过保留窗口或出现额外生产者时停止接管，重新确认数据恢复方案。

## 统一验证

`scripts/fault_baseline.py` 提供首轮可重复故障场景：单摄像机停报、在线但无视频、共同上游故障、独立故障不误合并、抖动/重复/乱序、重复派修与错误关闭保护，以及接入暂停/设备服务重启。它只接受全新 `capyiot-ms-verify-*` 离线目标，使用公共接口和真实 MQTTS/Kafka 链路；SQL 仅只读核对事件回执。它不修改故障判定参数、不控制真实摄像头、不调用真实模型。

先用 `--write-policy var/<run>/policy.json` 生成有界策略，完成代码提交后用本节统一入口的 `--groups build` 构建当前提交的候选镜像，再按控制工具执行被动启动和激活。`--provision --project <隔离项目> --env-file <bundle>/deployment.env --report-dir var/<run>/provision` 使用现有设备登记接口创建四台虚拟设备及拓扑，凭据保存在 bundle。执行场景时显式传入 `--project`、`--env-file`、`--devices <bundle>/video-devices.json`、`--policy`、`--build-report <本次build报告>/report.json` 和新的 `--report-dir`。构建报告必须对应当前提交和所选项目；运行中的应用必须匹配候选镜像 ID。

每次故障注入、异常可见、关联形成及恢复写入独立时间线。失败和准备失败保留在分母中，未执行场景不算通过，成功样本分位数单独命名；故障发生到发现与消息上报到可见分别解释。场景次数由本轮验证约定显式指定；当前每类一轮，复用已通过证据，优化前后各一个窗口，失败修复仅定向复验。单次观测不计算分位数，也不能据此推断生产 SLA 或真实模型质量。查询采样为串行、显式预热和样本数；原始 JSON/JSONL、策略、镜像与资源记录仅存本地忽略目录。所有编码完成后再统一执行测试及场景。

全部编码完成后才运行。必须选择隔离项目、候选 Compose、配置、全新报告目录和测试组，不连接默认体验环境：

```sh
python scripts/verify_microservices.py --project capyiot-ms-verify-local --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-local/deployment.env --report-dir var/verification/native-01 --groups unit build runtime protocol workflow agent browser recovery
```

测试组覆盖 Java/Python/前端、镜像、七应用与授权路由、MQTTS、维修验收、Agent 查询/确认/取消/恢复、浏览器和五库恢复。需要时加 `--install-browser`。只运行所选组，报告标记为 `PASSED_SELECTED_GROUPS`，不能将部分通过写成全部验收。恢复组另建隔离项目，完成后停止它；失败保留日志、容器和卷，不停止其他项目。

失败后的定向复验可使用新的报告目录，并显式传入 `--resume-rollout <原 ACTIVE rollout.json>`，只允许恢复该隔离项目的已激活目标，保留原失败证据；这不代表重新验证了空库启动。服务账号隔离、停机与独立重启由 `scripts/microservices_failure_smoke.py` 验证；`scripts/measure_microservices.py` 提供有界 API、设备上报、Kafka 暂停恢复及确认回执采样。两者要求显式的 `CAPYIOT_MS_TARGET`、`CAPYIOT_CREDENTIAL_FILE`、`CAPYIOT_CA_FILE` 和 `CAPYIOT_API_BASE`，目标必须是隔离验证项目，原始结果只保存在忽略目录。

旧阶段验证入口已移除，历史实现可在 Git 中查阅。适用的协议、维修和 Agent 场景由新入口注入 HTTPS、CA、账号文件和精确 Compose 目标。离线模型成功不代表真实模型、硬件兼容或性能验收通过。

入口的所选测试组不是完整 MS-09 的自动替代：服务故障注入、已有库升级、原历史数据连续性、真实模型、体验环境接管和量化指标必须分别保存证据，完成全部必需项后才能声明验收通过。源码边界检查可单独运行 `python scripts/check_microservices_boundaries.py --report var/verification/boundaries.json`，它只核对源码与配置，不启动或测试应用。

## 设备接入、接口与观测

### Agent 的 MCP 查询工具

Agent 默认通过 MCP stdio 子进程调用设备、状态历史、异常、故障、拓扑、工单及维修历史九个只读工具。应用启动时执行 MCP 初始化与工具发现，校验工具名称、参数和返回契约；目录不匹配会阻止启动。查询失败不会退回绕过 MCP 的直接业务调用。

MCP 进程与 Agent 一同运行在现有容器内，不新增业务服务、端口或数据库。入口为 `python -m app.mcp_server`，工作目录为 `agent-service`；标准输出只承载 MCP 协议。它只读取 `QueryMCPSettings` 对应的 `AGENT_` 配置，包括固定业务地址、用户 JWKS、内部 CA 和服务身份文件，不需要数据库密码、模型密钥或工单委托签名密钥。正常启动由 Agent 自动传入这些配置，不要把真实配置或用户令牌放进命令行。

每次工具调用的用户令牌和关联标识由应用注入 MCP 请求元数据，参数 Schema 不接受用户身份、访问地址或授权范围覆盖。MCP 服务独立校验用户 JWT 并向平台核对当前会话和权限，再通过原业务 API 查询；返回仍使用白名单投影。Agent 保留工具预算、审计、证据引用、历史重验及 SSE 进度。MCP 不开放创建正式工单、关闭故障、验收或任意 HTTP/SQL 工具；草稿准备、人工版本确认和可靠派发继续使用原流程。

MCP 通道失效时查询明确失败，不生成空结果或健康结论；应用的本地存活与就绪检查反映已观察到的通道故障，供容器或 Kubernetes 替换进程。远端业务及模型故障不会因此触发本地存活失败。新增协议、真实 stdio 和离线 Agent 回归在 `agent-service/tests/test_mcp.py`，统一验证时随 Agent 测试组运行；它们不调用真实模型，也不替代现场硬件或生产容量验证。

Agent 按运行标识记录模型请求数、工具调用数和输入/输出 Token；无有效输出时仅记录异常类型链，不记录异常原文、模型响应体或用户令牌。根因措辞校验区分“无法确定根因”等否定表达与肯定断言；结论仍须通过结构化证据和业务门禁核对，措辞校验不能代替证据。

2026-12-06 本地统一回归：Agent 154 项测试、Ruff 与源码服务边界检查通过，包含真实 stdio 查询和当前权限撤销验证。数据库集成使用独立临时 MySQL；本轮未调用真实模型、未构建或切换体验镜像，首次 Docker 未启动造成的夹具错误与后续通过记录分别保留在本地。

### 可选实时视频预览（不录像）

设备监控共用区域筛选，提供拓扑、列表和“实时视频”三种视图。选中真实摄像头后，画面直接嵌入监控页面，按需播放；异常、工单及工作台可进入同一设备上下文。
播放器支持暂停、重连、全屏；关闭、切到后台、退出登录或权限上下文变化时释放连接。
模拟摄像机在同一视图展示设备状态和来源，不伪造视频流。播放失败只描述播放器链路，设备健康仍由独立采集判断。园区工作台、异常和工单始终支持全部授权设备，不设置全局主摄像头或将任务强制绑定某台实机。 实体设备可以直接承担已有园区摄像机的位置，例如大厅摄像机；原模拟占位退役后保留资产历史，不再计入运行监控与统计。模拟器只为仍在用的模拟资产上报。

视频链路为摄像头 RTSP → MediaMTX 内存 HLS → 前端 Nginx → 浏览器 HLS.js。
Java 服务只校验当前用户对设备的 `device.read` 权限、实机绑定、投用状态和显式播放白名单；
Nginx 每个清单和分片请求都进行授权，平台登录令牌只通过请求头传递，不缓存授权结果。
摄像头凭据仅保存在忽略目录的媒体配置中，不进入浏览器；媒体容器不发布端口。

使用当前有效的采集器配置生成私有文件（工具不启动服务）：

```sh
python scripts/prepare_camera_preview.py --config var/<local-collector>/config.json --output var/bundles/<project>/camera-media
```

在已初始化的 Compose 参数中追加 `--env-file var/bundles/<project>/camera-media/preview.env`，
选择 `-f compose.microservices.yml -f infra/compose.camera-preview.yml --profile public --profile ingress --profile camera-preview`。
已激活环境仍须带原 `active.env`，保留原项目、镜像标签、证书、签名身份和数据卷；先构建匹配的设备、网关及前端镜像，再受控替换。
例如已有环境的有界启动命令末尾为 `up -d --no-deps --no-build device-service gateway frontend camera-media`。
不要用全新初始化流程覆盖已有环境，不要把含 RTSP 密码的配置、Compose 展开输出或日志提交到 Git。

媒体代理按需拉流；浏览器暂停或关闭时立即停止请求，代理在媒体会话超时回收后释放源；播放有分片传输延迟。
配置强制 `record=false`、`playback=false`、`dumpPackets=false`，HLS 分片仅在内存，容器只读且不挂载录像卷；
Nginx 禁用代理磁盘缓冲并返回 `Cache-Control: no-store`。没有录像、回放、抓拍功能。
该可选覆盖文件当前用于 Compose；Kubernetes 不因新增前端入口自动获得媒体代理部署。
Windows 直连网口的摄像头若不能从 Docker 网络访问，生成配置时加 `--native-windows`，
使用 [MediaMTX v1.22.1 官方 Windows 发行版](https://github.com/bluenviron/mediamtx/releases/tag/v1.22.1)
在宿主机运行 `mediamtx.exe <私有配置目录>/mediamtx.json`；HLS 仅监听 `127.0.0.1:18888`。
此模式只替换 `device-service gateway frontend`，不启动 `camera-media` 容器；已启动的该容器先单独停止。
前端通过 Docker Desktop 的 `host.docker.internal` 连接本机代理，授权和无录像约束保持一致。
Windows amd64 官方 ZIP 的 SHA256 为 `6e089bab90e6bc95ac1493665935c27c6f0c317df085785f14ed704c366b80a2`，
下载后必须核对；本地程序和凭据配置都保存在忽略目录，不安装开机自启。
配置依据 [MediaMTX 官方配置参考](https://mediamtx.org/docs/references/configuration-file)。

### 可选真实摄像头采集

升级时先部署匹配版本的设备、接入、故障、Gateway、AI 服务与前端并完成迁移，再启用采集器；旧版本不认识 `CAMERA_REPORT`，不要在采集启用后直接回滚旧消费者。下述可选 Compose 配置还需要同时启用 `public` 和 `ingress` profile，完整参数为 `--profile public --profile ingress --profile physical-camera`。Windows 未安装独立 Maven 时使用项目的 `backend/mvnw.cmd`。

`camera-collector` 是独立 Java 21 采集程序，与 AI 运维助手分开；使用 ISAPI Digest 读取设备身份、RTSP/TCP 检查视频 RTP 数据，经现有 MQTTS/Kafka 链路上报。当前代码面向海康 IPC，实际型号和固件必须实机验证；收到 RTP 不代表已解码、画质正常或录像成功。

先登记新的 IPC 资产，保存一次性平台设备密钥。在设备资料中打开“真实摄像头接入”，绑定采集器编号和从实机核实的序列号，启用并投用资产。旧模拟设备切换前先停用、撤销原会话；真实与模拟来源不能共同更新同一资产。

把 `camera-collector/config.example.json` 复制到本地 bundle 的 `camera-collector/config.json`，按实机修改私有 IPv4、端口、序列号、设备 ID；密码与平台密钥分别写入配置引用的本地文件，限制文件访问，不提交 Git。部署示例使用 `credentials/camera-password` 和 `credentials/platform-device-secret`；配置与 Secret 必须可被容器非 root 用户只读访问。摄像机密码不能复用平台登录密码。

可先构建 `mvn -f camera-collector/pom.xml package`，使用 `java -jar camera-collector/target/camera-collector-0.1.0-SNAPSHOT.jar <本地配置绝对路径> --probe` 仅探测摄像头、不连接平台。首次尚未知序列号时可暂用示例占位值，输出实机身份且状态为待核查；核对身份并同步本地配置与平台绑定后再运行。`--once` 只采集并上报一次，不绕过连续检测门槛；省略参数才持续运行。宿主机执行须将 Secret/CA 路径及平台地址改为宿主机可访问的实际值，TLS 不跳过校验。

Compose 部署显式叠加 `-f infra/compose.physical-camera.yml --profile physical-camera`，沿用目标项目、主 Compose 和 bundle 的环境参数；该组件不默认启动。确认 Docker 网络能访问摄像头 LAN；不通时可在同一局域网宿主机运行采集程序。仅采集器增加出站 LAN 网络，不公开摄像机账号或新增宿主机端口。

设备可访问需要两次成功观测，无法访问或无视频数据需要三次一致失败；认证、身份与协议错误显示待核查。采集器停报超过60秒后状态转为未知，不能从采集器心跳推断摄像机在线。历史结果不刷新当前状态。配置完成、离线测试通过、实机验收通过分别记录；不自动申请真实模型调用。

设备总览统计全部未退役资产，并分别返回在役、待投用与停用数量；总览与详情使用相同的实机观测校验，缺少有效观测不能显示正常。RTP 采样只说明该次取流结果，不代表录像完整或全时段视频质量。超时任务先筛选可能过期的在役设备，再逐一加锁并复核状态和投用条件，避免每轮锁定全部健康设备。

Redis 默认随 Compose 启动，只用于设备概览、区域短时读取缓存和多个 Gateway 共享的设备会话限流。它不保存业务权威状态，不决定派工、验收、故障关闭或 AI 证据有效性。设备概览新鲜窗口5秒、硬上限15秒，区域分别为60秒、300秒；命中仍检查当前身份和范围，并返回快照时间。资产/区域写成功后失效缓存代次；前端请求按会话、授权版本、园区与参数隔离，硬过期停止展示，刷新保留有效的上次结果。

Redis 使用独立 Secret、内部网络和 `noeviction`，不对宿主机暴露端口，不启用持久化。缓存连接失败或写入内存耗尽时受控回源数据库；新设备会话必须核实共享配额，超过120次/来源IP/分钟返回429，Redis不可用返回503，不自动降为每实例放行。既有MQTT会话继续按原协议工作。新 bundle 自动创建 `secrets/redis-password`；已有 bundle 升级前备份，再用相同初始化参数重开以补充缺少的Redis Secret，保留原密钥、密码和数据卷。显式关闭 `READ_CACHE_ENABLED` 只关闭读取缓存；`SESSION_RATE_LIMIT_DISTRIBUTED=false` 仅用于明确选择的本地开发模式。

登记资产与点位、网络/PoE/录像关系后，设备通过 HTTPS Session API 获取短期 RS256 JWT，以 deviceId 作为 MQTT username/clientId，JWT 只放 CONNECT password。Topic 为 `capyiot/v1/devices/{deviceId}/sessions/{sessionId}/events`，QoS 1、非 retained、专属发布 ACL；消息通过校验且 Kafka 确认后才完成接入端 ACK。重试保留事件 ID 与原内容，平台按独立流序号和服务端 epoch 去重、处理乱序。

停用、退役或轮换凭据撤销活动 Session，并通过持久化断连任务踢除旧连接。旧 JWT 在到期前仍可能通过离线验签，但旧会话不能更新平台状态。无实体设备时使用模拟器的 steady、switch-outage 场景；模拟器内存中的待发消息随进程退出丢失，不承诺离线持久化。 平台重启后，仅有停机前的过期心跳时显示未知；收到本次运行期间的新心跳后，才恢复心跳超时的离线判断，避免将平台监测空窗生成设备故障。

`GET /api/v1/openapi` 返回独立服务文档目录，需当前用户登录。主管工作台按待办分区独立读取，资产、故障、工单与事件支持数据库过滤分页；设备候选跨页搜索，单张工单仍最多100台。`GET /api/v1/incidents/{id}/closure-check` 仅解释当前关闭条件，要求原关闭权限，不改变门禁、状态或操作记录；实际关闭仍独立核对版本和权威事实。

主要业务路径为 `/devices`、`areas`、`monitoring-points`、`topology/context`、`events`、`anomalies`、`incidents`、`workorders`、`audit-records`。内部接口即使具有契约描述，也不能从网关直接调用。历史告警、事件、工单保持原 ID 的受范围过滤只读查询，旧 SSE 明确退役。

已确认草稿的历史引用如因查询范围或业务结果变化而无法复核，页面隐藏引用并提示先核对原工单，保留同一执行回执；确认前仍严格校验证据、revision 和 contentHash。读取仍检查草稿所有者及当前设备/故障权限，重复确认不生成第二笔执行。

页面保持蓝白灰浅色主题，业务数据在进入页面或手动刷新时获取。依赖不可用显示未知、缺失或待核对，不伪装为正常或零。工单未知结果保留当前登录内的原请求和幂等键，提供操作状态回查；浏览器整页重载后的手工未决请求需依据操作/工单记录核对，不从空列表推断没有执行。

监控按需启用 `monitoring` profile；基础配置默认关闭追踪导出。候选 Prometheus 使用内部 CA 采集六个 Java 应用，Gateway 通过专用容器内管理端口采集；Agent 不伪装 JVM 指标。可在本地配置 `MS_PROMETHEUS_URL=http://prometheus:9090`、`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://jaeger:4318/v1/traces` 后显式启动对应 profile 并重建需更新配置的容器。监控使用候选项目自己的卷，保留原监控数据；应用与可选组件均有资源上限，这些是配置预算，不是实测容量。

退役 Helm Chart 和旧 Kubernetes 辅助发布脚本已移除，Grafana 共用配置位于 `infra/grafana/`。当前七应用及前端的 Kubernetes 部署使用独立的 [Kustomize 清单与发布工具](infra/k8s/README.md)，基础设施保持集群外运行；现有微服务 Compose 部署继续保留。代码交付、隔离运行验收与已有体验环境接管分别记录，所选测试组通过不代表完整云原生验收通过。

## 主管体验统一验证与实测

故障基线以真实设备为主。`scripts/physical_baseline.py` 在空的 `capyiot-ms-verify-*` 隔离环境中登记一台实机，读取现有本地摄像头配置，生成独立平台密钥并运行原生采集器。参数为 `--project`、`--env-file`、`--camera-config`、`--build-report`、`--report-dir`，构建报告必须对应当前提交与目标；凭据和报告只能写入忽略目录 `var/`。原配置保持不变。采集稳定后报告阶段为 `WAIT_DISCONNECT`，再由现场人员断网；记录平台离线及异常后阶段为 `WAIT_RECONNECT`，再恢复网线。随后验证采集器停报转为未知、后端容器重启后的真实数据恢复。TCP 最后成功与首次失败给出故障时间区间，不能把人工回复时间当作精确断网时间。向报告目录的 `control.json` 写入 `{"stop": true}` 可中止并清理本次采集进程；隔离容器与数据保留供检查。该脚本不改摄像头配置、不生成虚假设备事件、不调用真实模型。

`scripts/fault_baseline.py` 的虚拟设备场景只补充实机不便覆盖的关联、乱序、重放与并发边界。两类结果分别保留，模拟规模不能作为真实接入规模，单台实机的观测也不代表系统容量。

故障基线默认每类只运行一轮，已完成的场景通过本地策略的 `scenarios` 排除，不重复制造故障。单次延迟只报告观测值，不生成 P95 等分位数；附带读取也仅采样一次、不额外预热。补充场景中的 `pipeline-recovery` 只验证消息接入暂停后的积压处理，设备服务重启使用实机报告中的既有结果。

`scripts/profile_device_pipeline.py` 只读关联实机正常上报在设备事件、设备 Outbox 与故障 Inbox 中的记录，用于拆分接入收件、Outbox 转发和故障侧记录之间的时间。参数为 `--project`、`--env-file`、`--device-id`、`--report-dir`，默认采一个包含6条正常观测的窗口，不注入故障或调用模型。数据库时间戳表示插入/更新里程碑，不是精确提交或 CPU 耗时；区间有重叠，不能累加，也不能与包含连续失败判定的断网发现时间混用。

设备服务在写入 Outbox 的本地事务成功提交后，合并触发一次异步转发唤醒；单线程、有界队列保留提交过程中新增的唤醒。原500毫秒扫描、数据库租约、同设备顺序、Kafka确认及重试/死信规则继续生效，内存通知丢失仍由扫描恢复。设置 `CAPYIOT_OUTBOX_COMMIT_WAKEUP_ENABLED=false` 可关闭设备服务的提交唤醒，恢复周期扫描方式；回滚事务不会触发发送。

真实模型评估使用 `scripts/real_agent_evaluation.py`，仅对明确命名的隔离目标临时覆盖 Agent 模型配置，单题最多6次模型响应与6次工具调用；原密钥不改，结束后恢复离线配置。每道本地固定题执行一次，失败、SSE、证据和实际运行镜像分别留存；结构断言通过后仍需审阅结论是否超出证据。真实模型可以准备草稿，正式工单仍须核对具体版本后明确确认。

`scripts/complete_agent_workflow.py --execute` 可在隔离目标验证已审阅草稿或显式选中的现有工单，使用不同维修人与验收人。`--reviewed-draft` 绑定具体草稿版本、内容摘要及载荷；`--existing-order` 复用已有未处理工单。提供 `--devices` 时仅能向该 bundle 的模拟资产发送健康观测；实机核查不使用虚拟上报。待关闭故障的新草稿被业务门禁拒绝时保留拒绝结果，不更改故障状态来促成演示；平台核查与现场维修、RTP观测与录像验收分别说明。

先完成源码后统一执行验证；浏览器读取基础用例通过 `npm exec -- playwright test --config playwright.reads.config.ts` 使用独立Vite开发服务器，其余业务用例对已启动的隔离环境执行。`playwright.large-scope.config.ts` 需要先准备大范围测试数据，显式设置 `CAPYIOT_LARGE_SCOPE_TESTS=true`；不会默认把测试数据写入体验库。

`measure_supervisor.py` 要求 `capyiot-ms-verify-*` 离线目标和新的本地报告目录，采集0/120/1000设备的API p50/p95、错误、缓存计数和采样窗口内的应用SQL数。只有显式 `--seed` 才写入专属园区的惰性测试资产，测试资产不能接入；不会从开发 `.env` 读取凭据。`frontend/scripts/measure-supervisor.mjs` 分别采集页面完整读取和刷新反馈，要求回环URL、凭据文件和新的 `var/` 报告目录。旧新版串行测量，同一数据与资源，原始失败和无改善结果均保留；页面、接口和生产容量指标分别解释。

`verify_supervisor_redis.py` 仅在命名的离线隔离环境短暂停止Redis，验证读取受控降级、新会话503和既有MQTT持续上报，最后恢复Redis并停止本次模拟器。它不针对体验环境执行，不调用真实模型。

本次迁移为增量索引：设备V17、故障V8、工单V7；不删除业务表，不修改已有迁移checksum。切换前冻结写入、保存五库及原镜像/配置、核对未决操作和位点，再恢复新版。回退应用需保留现有数据并独立核查；已产生新写入时禁止自动把旧数据库备份覆盖回来。Redis缓存可重建，缓存内容不是数据库回退依据。

演示场景维护脚本只支持纯模拟数据。存在真实摄像机绑定、采集记录或非模拟资产时，整体重置会拒绝执行；不得用它清理混合接入环境。


混合接入园区的历史噪声清理使用 `scripts/park_scene_maintenance.py`，与纯模拟场景整体重置分开。它仅支持本地体验项目：先停止原生采集器，通过 `archive` 排空消息、冻结写入者并备份五库和凭据，再通过 `prune` 删除截止时间以前已恢复、未关联工单的模拟异常及自动关联记录。两步均须显式提供项目、环境文件、独立报告目录、带时区截止时间和 `--execute`。有效园区资产、真实设备绑定、工单、Agent、账号、消费位点和去重记录保留；完成后显式恢复服务与采集器。备份和报告只写入忽略目录 `var/`。
