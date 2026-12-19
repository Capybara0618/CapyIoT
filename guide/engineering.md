[← CapyIoT](../README.md)　·　[架构图](media/architecture.svg)　·　[部署手册](operations.md)

# 设计与实测

[![前端、后端、视频接入、运维助手与部署技术栈](media/stack.svg)](media/stack.svg)

[摄像机采集器](../camera-collector/) · [后端服务](../backend/) · [运维助手](../agent-service/) · [前端](../frontend/) · [Docker Compose](../compose.microservices.yml) · [Kubernetes](../infra/k8s/README.md)

**巡检和播放分别传输。** 采集器通过 ISAPI 核验设备身份，通过 RTSP 拉流检查 RTP 数据。Kafka 传递设备观测。用户点击播放后，MediaMTX 按需拉流，浏览器通过授权的 HLS 入口观看。[实机巡检](operations.md#可选真实摄像头采集) · [配置实时预览](operations.md#可选实时视频预览不录像)

**查询和建单分别授权。** 运维助手通过只读 MCP 工具查询当前用户可见的记录。主管确认具体版本的草稿后，派发器才调用工单服务。网络中断时，重试沿用原命令的幂等键。[配置 DeepSeek](operations.md#全新隔离环境) · [MCP 查询权限](operations.md#agent-的-mcp-查询工具)

演示片有一台真实海康摄像机。下文的规模测试使用模拟设备，故障回放使用人工标注的接线与事件，模型测评使用合成业务记录。三组对照均来自 2026 年 12 月 12 日的本地实验，每个版本各跑一次。代码范围见 [6b8334c 至 f28ef1a](https://github.com/Capybara0618/CapyIoT/compare/6b8334c...f28ef1a)。

## 上报后多久能看到新状态

接入服务校验设备会话与上报内容，以设备 ID 作为 Kafka 消息键。设备服务在同一事务内写入设备状态与 Outbox。事务提交后会唤醒投递器，定时扫描负责补投。不同设备可以并行发送，同一设备按顺序处理。

```mermaid
sequenceDiagram
    participant C as 采集器
    participant I as EMQX 与接入服务
    participant K as Kafka
    participant D as 设备服务
    participant M as 设备库
    participant A as 故障服务
    C->>I: MQTTS 上报
    I->>K: 按设备 ID 发布观测
    K->>D: 消费分区内的记录
    D->>M: 核对会话、事件 ID 与采样序号
    alt 有效的新观测
        D->>M: 同一事务写状态与 Outbox
        D->>K: 投递器发布设备事件
        K-->>D: 确认写入
        D->>M: 记录投递结果
        K->>A: 设备事件
        A->>A: Inbox 去重并核对事发拓扑
    else 重复或迟到的观测
        D->>D: 保留较新的状态
    end
```

例如，采样 42 已经恢复在线，采样 41 的离线记录此时才到达。事件 ID 可以识别重发，但两个采样拥有不同 ID，所以还要校验序号。投递器在 Kafka 已接收、数据库尚未记录确认时退出，也可能导致重发。消费端用 Inbox 拦截重复事件。

**测量方法**　同机同一组 1,000 台模拟设备经 EMQX 上报，每台每 10 秒一条，共两轮。每版先预热，再固定每 10 台抽取 1 台，每约 100 ms 查询一次设备列表。200 个样本从客户端实际发送算到首次查到对应设备及采样时间，包含 HTTP 与轮询开销。P95 取升序第 190 个值。

| 阶段 | 状态可查 P95 | 故障服务收到全部观测的数量 |
| --- | ---: | ---: |
| 基线 | 1,457 ms | 2,000 / 2,000 |
| 并行投递与消费并发调整 | 7,298 ms | 2,000 / 2,000 |
| 在上一阶段上增加分区内小批提交 | **623 ms** | 2,000 / 2,000 |

中间版本的下游收件更快，设备可查延迟却升高了。最后一版把同分区连续的普通状态观测按最多 12 条合并提交，逐条保存收件与判定。整批校验失败后回退到逐条处理。心跳、实机巡检和故障事件仍单独提交。多项改动共同影响结果，这个实验只测状态消息，不涉及千路视频解码。

[接入校验](../backend/device-ingestion/src/main/java/io/capyiot/ingestion/VideoIngress.java) · [消费与小批提交](../backend/device-service/src/main/java/io/capyiot/device/video/DeviceStateRuntime.java) · [状态判定](../backend/device-service/src/main/java/io/capyiot/device/video/DeviceStateService.java) · [Outbox](../backend/shared-contract/src/main/java/io/capyiot/outbox/OutboxRelay.java) · [测量脚本](../scripts/measure_device_visibility.py)

## 哪些异常应当一起排查

园区入口和办公楼同时失联时，要沿事发时的接线向上查。只有多条支路的症状、发生时间和上游告警能互相印证时，才把它们放在一起。故障期间改过接线、存在多个候选上游或采样时间冲突时，保留独立线索。

**测量方法**　先冻结 24 组人工标注，再对比[级联关联规则](https://github.com/Capybara0618/CapyIoT/commit/4323122)调整前后的结果。回放经过故障服务和 MySQL，设备、接线和工单由测试替身提供。

| 核对项 | 原有规则 | 逐支路核对历史拓扑 |
| --- | ---: | ---: |
| 有明确排查目标时，首选与标注一致 | 13 / 20 | **20 / 20** |
| 证据不足时，暂缓推荐 | 4 / 4 | 4 / 4 |
| 独立异常被错误归入其他故障 | 4 / 40 | **0 / 40** |
| 142 条活动异常归成的排查项 | 89 | 62 |

同一上游问题可以对应多个下游告警。单看排查项变少，无法判断有没有把两个独立问题合在一起，因此同时检查误合并和暂缓推荐。这里的标注回答“先查哪里”，现场根因仍由主管结合证据确认。

[关联规则](../backend/alarm-service/src/main/java/io/capyiot/alarm/fault/NetworkCorrelation.java) · [冻结场景](../backend/alarm-service/src/test/java/io/capyiot/alarm/fault/CorrelationHoldout.java) · [回放入口](../backend/alarm-service/src/test/java/io/capyiot/alarm/fault/CorrelationReplay.java)

## 助手能否接着上一个问题查

用户先问“这是什么原因”，再问“会影响哪些设备”。助手沿用当前异常、待查对象和时间基准，按当前用户权限读取证据。存在重名设备时，保留候选项供下一轮澄清。查询经过只读 MCP 工具，建单则走草稿确认和幂等派发两步。

**测量方法**　[对照版本](https://github.com/Capybara0618/CapyIoT/compare/6b8334c...6dbebb9)使用同一 DeepSeek 模型和固定的合成 MCP 业务数据。24 组任务共 42 轮，按首次作答计分。整组每一轮都满足预设要求才算通过。另有 4 组权限用例单独检查。

普通对话历史下通过 13 组，加入调查状态后通过 21 组。逐题对比有 9 组改善、1 组回退。剩余问题涉及指代澄清、混淆收件时间，以及网页播放建议。该结果只描述这组题的完成情况，真实现场的设备、权限和模型响应都会变化。

[调查状态](../agent-service/app/investigation.py) · [只读工具](../agent-service/app/mcp_server.py) · [草稿确认](../agent-service/app/drafts.py) · [可靠派发](../agent-service/app/dispatcher.py) · [模型对照脚本](../scripts/compare_agent_diagnosis.py)

真实摄像机的接线、拔线、恢复和采集器停报测试见[实机基线入口](../scripts/physical_baseline.py)。要在自己的环境中运行基线，请先阅读[验证条件](operations.md#主管体验统一验证与实测)。
