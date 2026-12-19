# CapyIoT · 园区智能物联运维平台

摄像机显示在线，为什么看不到画面？几台设备同时失联，该先查哪台交换机？

CapyIoT 把实时画面、设备巡检、网络拓扑和维修记录放在同一个工作台。值班人员可以从一条异常开始，追问运维助手、回查证据，再决定是否派修。

[![CapyIoT 产品演示，含海康摄像机实机预览，时长 1 分 07 秒](guide/media/cover.webp)](https://github.com/Capybara0618/CapyIoT/releases/download/demo-2026-12/CapyIoT-Web.mp4)

<p align="center">
  <a href="https://github.com/Capybara0618/CapyIoT/releases/download/demo-2026-12/CapyIoT-Web.mp4"><strong>下载演示片 · 1080p</strong></a>　 ·
  <a href="guide/quickstart.md">本地体验</a>　 ·
  <a href="#产品画廊">产品画廊</a>　 ·
  <a href="#系统架构">系统架构</a>　 ·
  <a href="guide/engineering.md">设计与实测</a>
</p>

演示环境接入了 **1 台海康威视网络摄像机和 8 台模拟设备**。大厅摄像机的画面来自实机。交换机异常用模拟设备演示，片尾另建了一张日常巡检单。视频已剪去部分等待时间。

## 从实时画面到一次排障

| 01　检查现场画面 | 02　回看事发时的接线 |
| :--- | :--- |
| [![海康摄像机实机视频与取流状态](guide/media/camera.webp)](guide/media/camera.webp) | [![从关联依据回看上游交换机与下联设备](guide/media/diagnosis.webp)](guide/media/diagnosis.webp) |
| 设备能响应请求，视频流也有数据吗？采集器分开检查这两件事。采集器停报后，过期状态转为未知。 | 设备已经恢复，仍能回看事发时的告警与接线。多条支路指向同一上游时，平台给出优先排查建议。 |
| **03　接着追问影响范围** | **04　审阅巡检工单** |
| [![运维助手查询异常记录并列出四台关联设备](guide/media/assistant.webp)](guide/media/assistant.webp) | [![主管核对草稿后确认创建正式巡检工单](guide/media/review.webp)](guide/media/review.webp) |
| 从异常详情发起调查，再问“会影响哪些设备？”助手沿用同一条异常，列出相关设备和证据来源。 | 主管核对草稿后，工单才进入待派修列表。维修人提交处理结果，另一位有权限的人员负责验收。 |

## 本地体验

准备 Git、Docker Compose、uv 和 Python 3.12，即可用模拟设备完成一次故障演练，无需摄像机或模型密钥。

**[按步骤启动并模拟交换机故障 →](guide/quickstart.md)**

演练中可以观察两台摄像机从在线到失联、再到恢复，并在异常详情查看共同上游。离线模式使用预设模型响应。接入自己的设备或模型时，请按需配置以下组件。

[实机巡检](guide/operations.md#可选真实摄像头采集) · [实时预览](guide/operations.md#可选实时视频预览不录像) · [DeepSeek 配置](guide/operations.md#全新隔离环境) · [MCP 查询权限](guide/operations.md#agent-的-mcp-查询工具)

## 产品画廊

点击截图查看大图。东门故障演练展示了从关联异常到维修验收的过程，和上面的九台设备演示使用不同的数据。

| 运维工作台 | 设备拓扑 |
| :---: | :---: |
| [![主管工作台中的待办与设备概况](guide/media/dashboard.webp)](guide/media/dashboard.webp) | [![园区摄像机、录像主机和交换机的上下联关系](guide/media/network.webp)](guide/media/network.webp) |
| **关联依据** | **多轮排障** |
| [![东门两台摄像机的共同上游与接线依据](guide/media/paths.webp)](guide/media/paths.webp) | [![助手按时间和设备核对异常](guide/media/chat2.webp)](guide/media/chat2.webp) |

<details>
<summary>查看更多界面 · 登录、维修、派工与处理结果</summary>

| 园区登录页 | 异常处理结果 |
| :---: | :---: |
| [![CapyIoT 登录页](guide/media/login.webp)](guide/media/login.webp) | [![设备恢复与已关闭工单](guide/media/closed.webp)](guide/media/closed.webp) |

[![主管待派修列表中的大厅摄像机巡检单](guide/media/orders.webp)](guide/media/orders.webp)

<p align="center"><img src="guide/media/repairer.webp" width="270" alt="维修人员手机端工作台，显示待接单、维修中与验收退回的任务"></p>

</details>

## 系统架构

**巡检和播放走两条链路。** 采集器通过 ISAPI 核验设备身份，通过 RTSP 拉流检查 RTP 数据。上报到 Kafka 的是设备观测。用户点击播放后，MediaMTX 才按需拉流，浏览器通过受权限保护的 HLS 入口观看。

[![五条数据流，分别展示设备巡检、故障关联、实时预览、运维调查与人工确认](guide/media/architecture.svg)](guide/media/architecture.svg)

**查询和建单分别授权。** 运维助手通过只读 MCP 工具查询当前用户可见的记录。主管确认具体版本的草稿后，派发器才调用工单服务。网络中断时，重试沿用原命令的幂等键。

[![前端、Java 后端、设备与视频、Python Agent、部署与观测技术栈](guide/media/stack.svg)](guide/media/stack.svg)

[摄像机采集器](camera-collector/) · [后端服务](backend/) · [运维助手](agent-service/) · [前端](frontend/) · [Docker Compose](compose.microservices.yml) · [Kubernetes](infra/k8s/README.md)

## 两个工程问题

**消息已经发出，值班人员多久能查到新状态？**

1,000 台模拟设备每 10 秒各上报一次，连续两轮，抽样 200 次。调整事件投递并对同一分区的普通状态观测分批提交后，上报到状态可查的 P95 从 **1,457 ms 降至 623 ms**。中间版本曾退化到 7,298 ms。[查看三个阶段的对照与事件时序](guide/engineering.md#上报后多久能看到新状态)

**合并告警，会把独立故障也合进去吗？**

24 组标注场景回放中，142 条活动异常从 89 个排查项归为 **62 个**。逐支路核对历史拓扑和告警后，40 条标注为独立的异常中，误合并从 **4 条降至 0 条**。[查看标注方式与暂缓推荐的条件](guide/engineering.md#哪些异常应当一起排查)

以上为本地模拟实验。另见 [Agent 多轮任务对照与未通过案例](guide/engineering.md#助手能否接着上一个问题查) 和 [验证、升级与恢复手册](guide/operations.md)。
