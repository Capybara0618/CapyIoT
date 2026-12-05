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
        <div class="video-actions">
          <RouterLink :to="'/devices?id=' + deviceId">查看设备</RouterLink
          ><RouterLink :to="'/topology?deviceId=' + deviceId">维护关系</RouterLink
          ><RouterLink :to="'/events?deviceId=' + deviceId">查看事件</RouterLink>
        </div>
      </section>
    </section>
  </div>
</template>
