<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import DevicePicker from '../components/DevicePicker.vue'
import ReadState from '../components/ReadState.vue'
import ValueBadge from '../components/ValueBadge.vue'
import { label, type Device } from '../video'
import { scopedSnapshot } from '../scopedReads'
import { useScopedRead } from '../composables/useScopedRead'
import { usePageQuery } from '../composables/usePageQuery'
import { formatTime } from '../domain'
const route = useRoute(),
  url = usePageQuery(),
  deviceId = ref(String(route.query.deviceId ?? ''))
const read = useScopedRead((signal) =>
  scopedSnapshot<Device>('/devices/' + encodeURIComponent(deviceId.value), { signal }),
)
watch(
  deviceId,
  async (id) => {
    read.clear()
    await url.update({ deviceId: id })
    if (id) await read.refresh(true)
  },
  { immediate: true },
)
</script>
<template>
  <div class="video-page">
    <PageHeader />
    <section class="video-panel">
      <h2>设备接入与核查</h2>
      <ol class="connection-steps">
        <li>
          <span>01</span><strong>登记资产</strong>
          <p>明确设备与安装区域</p>
        </li>
        <li>
          <span>02</span><strong>保存密钥并投用</strong>
          <p>安全配置接入身份</p>
        </li>
        <li>
          <span>03</span><strong>建立关系与点位</strong>
          <p>补齐实际连接关系</p>
        </li>
        <li>
          <span>04</span><strong>核查实际上报</strong>
          <p>分别检查连接与业务</p>
        </li>
      </ol>
      <p class="video-notice">
        登记不等于已经接入。支持真实摄像机采集与模拟设备上报。真实摄像机需绑定采集器和序列号，再由本地采集器读取
        ISAPI、检查 RTSP 视频流。平台不存储视频。
      </p>
      <DevicePicker v-model="deviceId" label="接入核查设备" :active-only="false" /><ReadState
        :status="read.status.value"
        :error="read.error.value"
        @retry="read.refresh()"
      />
      <section v-if="read.data.value">
        <h3>{{ read.data.value.name }} · {{ read.data.value.assetCode }}</h3>
        <table class="video-table">
          <tbody>
            <tr>
              <th>登记状态</th>
              <td>已登记 · {{ read.data.value.areaName }}</td>
            </tr>
            <tr>
              <th>使用状态</th>
              <td>{{ label(read.data.value.assetStatus) }}</td>
            </tr>
            <tr>
              <th>连接状态</th>
              <td><ValueBadge :value="read.data.value.connectivityStatus" /></td>
            </tr>
            <tr>
              <th>
                {{ read.data.value.managedSource === 'HIKVISION' ? '最近采集上报' : '最近心跳' }}
              </th>
              <td>{{ formatTime(read.data.value.lastHeartbeatReceivedAt) }}</td>
            </tr>
            <tr>
              <th>最近业务数据</th>
              <td>{{ formatTime(read.data.value.lastBusinessDataReceivedAt) }}</td>
            </tr>
            <tr>
              <th>业务健康</th>
              <td>
                {{
                  read.data.value.healthAvailability === 'AVAILABLE'
                    ? label(read.data.value.healthStatus)
                    : '评估不可用，待核查'
                }}
              </td>
            </tr>
            <tr>
              <th>数据新鲜度</th>
              <td><ValueBadge :value="read.data.value.dataFreshness" /></td>
            </tr>
            <tr>
              <th>关系事实</th>
              <td>
                网络 {{ read.data.value.networkDependencies?.length ?? 0 }} · PoE
                {{ read.data.value.powerDependencies?.length ?? 0 }} · 录像
                {{ read.data.value.videoChannels?.length ?? 0 }}（当前可见范围）
              </td>
            </tr>
          </tbody>
        </table>
        <p class="video-notice">
          心跳在线仍须核查业务数据；没有实际上报时保持未知或无数据，页面步骤不会改变设备状态。
        </p>
        <div class="video-actions">
          <RouterLink :to="'/devices?id=' + deviceId">查看设备</RouterLink
          ><RouterLink :to="'/topology?deviceId=' + deviceId">维护关系</RouterLink
          ><RouterLink :to="'/events?deviceId=' + deviceId">查看事件</RouterLink>
        </div>
      </section>
    </section>
    <div class="video-grid">
      <section class="video-panel">
        <h2>选择上报来源</h2>
        <p>
          真实设备：配置本地采集器的
          IP、端口与独立凭据文件。采集器在线不代表摄像机健康。模拟设备：由运行环境启动设备模拟器，模拟器按设备身份取得会话，通过MQTTS上报。此页面不会启动进程或伪造心跳。
        </p>
        <p>
          接入凭据仅在登记或轮换时显示一次，遗失请显式更换设备密钥。不要将密钥粘贴给AI或写入日志。
        </p>
      </section>
      <section class="video-panel">
        <h2>三个状态分别核查</h2>
        <p>连接：在线 / 离线 / 未知。</p>
        <p>健康：正常 / 异常 / 待核查。</p>
        <p>新鲜度：新鲜 / 陈旧 / 无数据。</p>
        <p>工单待独立验收属于维修流程，不属于设备接入状态。</p>
      </section>
    </div>
    <details class="video-panel">
      <summary>技术接入边界</summary>
      <p>设备HTTPS会话入口 → MQTTS/EMQX → device-ingestion → Kafka → 平台状态与故障处理。</p>
      <p>
        设备端配置授权身份、一次性设备密钥、证书信任及对应Topic；平台按设备会话与消息序号核对，旧会话在轮换、停用或退役后不能继续更新状态。
      </p>
    </details>
  </div>
</template>
