[← CapyIoT](../README.md)

# 本地体验 · 两台摄像机同时离线

这次演练用一台交换机、两台摄像机和一台录像存储主机。模拟器会上报交换机故障，并暂停两台摄像机的心跳。你可以在工作台追踪异常、核对事发时的连线，再观察恢复前后的状态。

设备使用模拟数据，服务间通过 HTTPS、MQTTS 和 Kafka 通信。离线模型只提供预设响应。体验自由对话需要[配置真实模型](operations.md#全新隔离环境)，查看实时画面需要[接入摄像机](operations.md#可选真实摄像头采集)和[配置媒体代理](operations.md#可选实时视频预览不录像)。

## 1. 准备环境

安装 Git、Docker（含 Compose v2）、uv 和 Python 3.12。首次构建需要联网拉取镜像和依赖。下列命令在仓库根目录运行，每行是一条完整命令，可在 PowerShell 或 Bash 中执行。每一步成功后再执行下一步。

```sh
git clone https://github.com/Capybara0618/CapyIoT.git
cd CapyIoT
uv sync --project agent-service --locked
uv run --project agent-service --no-sync python scripts/init_microservices.py --project capyiot-ms-verify-tour --bundle var/bundles/capyiot-ms-verify-tour --mode fresh --model-mode offline
```

使用全新的项目名和数据卷。示例占用本机 28088、28443、28883 端口。端口冲突时可在新生成的 `var/bundles/capyiot-ms-verify-tour/deployment.env` 中修改对应端口。若同机还有其他开发环境，可在构建前把该文件的 `MS_IMAGE_TAG` 改成独立标签，例如 `tour-local`。

## 2. 构建并启动

先构建镜像并检查配置，再启动迁移，最后启用事件消费、故障扫描和网页入口。启动和激活之间请保持代码版本与镜像不变。

```sh
docker compose --project-directory . -p capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env -f compose.microservices.yml -f infra/compose.microservices-test.yml --profile public --profile ingress build
uv run --project agent-service --no-sync python scripts/microservices_control.py preflight --project capyiot-ms-verify-tour --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --report-dir var/rollouts/tour
uv run --project agent-service --no-sync python scripts/microservices_control.py start-passive --project capyiot-ms-verify-tour --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --report-dir var/rollouts/tour --execute
uv run --project agent-service --no-sync python scripts/microservices_control.py activate --project capyiot-ms-verify-tour --compose-file compose.microservices.yml --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --report-dir var/rollouts/tour --execute
```

打开 [本地工作台](http://localhost:28088)，使用 **supervisor** 登录。密码由初始化脚本随机生成，在本机 `var/bundles/capyiot-ms-verify-tour/secrets/demo-admin-password` 文件中。维修人员账号为 `repairer`，密码在同目录的 `demo-operator-password`。请勿分享或提交 `var/` 中的内容。

## 3. 让四台模拟设备上线

先运行一次登记命令，再启动持续上报。保持这个终端运行。

```sh
uv run --project agent-service --no-sync python scripts/fault_baseline.py --provision --project capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --report-dir var/rollouts/tour-assets
uv run --project agent-service --no-sync python scripts/rehearse_fault.py --project capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env serve
```

打开「设备监控 → 拓扑」，确认 **4 台在线、0 台离线**。两台摄像机应连接到同一台交换机。同一批设备只启动一个上报进程。

## 4. 触发异常，再恢复

另开终端，回到仓库根目录，运行下面这条命令。

```sh
uv run --project agent-service --no-sync python scripts/rehearse_fault.py --project capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env trigger
```

打开「异常处理」，按下面的顺序观察。**第一次只看到交换机告警是正常的**。摄像机停止上报后，平台会等心跳超时再判定离线，默认超时时间为 45 秒。

| 观察时机 | 设备监控 | 异常处理 |
| --- | --- | --- |
| 刚触发，收到交换机告警后 | 4 台在线 | 出现「交换机运行异常」 |
| 约一分钟后 | 2 台在线、2 台离线 | 归为一条「交换机及下联设备通信异常」，涉及 3 台设备 |

打开这条异常，在「关联依据」中展开「事发时的直连关系」。两条记录分别指向一台摄像机，上游都是同一台交换机。交换机仍能上报告警，所以它计入受影响设备，但没有计入离线设备。

看完两条关系后，在第二个终端恢复上报。

```sh
uv run --project agent-service --no-sync python scripts/rehearse_fault.py --project capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env recover
```

等下一轮上报后，「设备监控」应恢复为 **4 台在线、0 台离线**。回到「异常处理」，同一条记录会显示「设备已恢复」。主管仍可以回看事发时的接线，核对原因，再决定是否结案。

## 5. 停止与再次体验

先让上报进程退出，等第一个终端返回后再停止本次演练的容器。下面的命令保留容器和卷。

```sh
uv run --project agent-service --no-sync python scripts/rehearse_fault.py --project capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env stop
docker compose --project-directory . -p capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --env-file var/bundles/capyiot-ms-verify-tour/active.env -f compose.microservices.yml -f infra/compose.microservices-test.yml --profile public --profile ingress stop
```

再次体验时，启动已有的激活环境。等服务就绪后只需重跑第 3 步的 `serve`，无需重复初始化或登记。

```sh
docker compose --project-directory . -p capyiot-ms-verify-tour --env-file var/bundles/capyiot-ms-verify-tour/deployment.env --env-file var/bundles/capyiot-ms-verify-tour/active.env -f compose.microservices.yml -f infra/compose.microservices-test.yml --profile public --profile ingress start
```

## 启动中断时

先核对 `var/rollouts/tour/rollout.json` 中的阶段，并用 `docker ps -a --filter name=capyiot-ms-verify-tour` 查看本次演练的容器。已有数据的升级、接管与恢复请参阅[运维手册](operations.md)。

如果阶段停在 `PASSIVE_STARTING` 且还没有创建容器，检查 Docker 的网络分配情况。若 Docker 报错 `all predefined address pools have been fully subnetted`，说明默认地址池已用完。为本项目的 `capyiot-ms-verify-tour_internal` 网络分配与现有 Docker 网络和本机路由都不重叠的子网后，可从第 2 步的 `start-passive` 继续。无需重新初始化或删除其他项目的网络。
