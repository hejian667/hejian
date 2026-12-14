<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { Bluetooth, BluetoothConnected, X } from '@lucide/vue'
import { bluetoothState } from '../bluetooth'

const BLE_SERVICE_UUID = '8b1f2a90-73e4-4d5c-a61b-5f298e7c1042'
const BLE_TELEMETRY_UUID = '3f6c9d21-5a84-4b70-9e13-c2a8f7460d55'
const dialog = ref()
let bleDevice
let bleCharacteristic
let bleValueHandler
let bleDisconnectHandler
let connectionAttempt = 0

const bleStatusLabel = computed(() => ({
  unsupported: '此浏览器不支持 Web Bluetooth',
  disconnected: '未连接',
  connecting: '正在连接',
  connected: '已连接',
  error: '连接失败',
}[bluetoothState.status]))

function open() {
  if (!dialog.value?.open) dialog.value?.showModal()
}

function receiveBluetoothValue(value) {
  const legacyFrame = value.byteLength === 11
  if (!legacyFrame && value.byteLength !== 17) {
    bluetoothState.error = `收到 ${value.byteLength} 字节 BLE 数据帧，无法解析`
    return
  }
  const flags = value.getUint8(legacyFrame ? 10 : 16)
  const epochSeconds = value.getUint32(0, true)
  const airValid = (flags & 0x01) !== 0
  const soilValid = (flags & 0x02) !== 0
  const npkValid = !legacyFrame && (flags & 0x08) !== 0
  const temperature = value.getInt16(4, true)
  const humidity = value.getUint16(6, true)
  const ph = value.getInt16(8, true)
  const nitrogen = legacyFrame ? null : value.getUint16(10, true)
  const phosphorus = legacyFrame ? null : value.getUint16(12, true)
  const potassium = legacyFrame ? null : value.getUint16(14, true)
  bluetoothState.telemetry = {
    sampled_at: epochSeconds ? new Date(epochSeconds * 1000).toISOString() : null,
    received_at: new Date().toISOString(),
    temperature: airValid ? temperature / 10 : null,
    humidity: airValid ? humidity / 10 : null,
    ph: soilValid ? ph / 100 : null,
    nitrogen: npkValid ? nitrogen : null,
    phosphorus: npkValid ? phosphorus : null,
    potassium: npkValid ? potassium : null,
    soil_valid: soilValid,
    npk_valid: npkValid,
    npk_calibrated: !legacyFrame && (flags & 0x04) !== 0,
  }
  bluetoothState.error = ''
}

function handleBluetoothValue(event) {
  receiveBluetoothValue(event.target.value)
}

function releaseBluetooth(device = bleDevice) {
  if (bleCharacteristic && bleValueHandler) {
    bleCharacteristic.removeEventListener('characteristicvaluechanged', bleValueHandler)
  }
  if (device && bleDisconnectHandler) {
    device.removeEventListener('gattserverdisconnected', bleDisconnectHandler)
  }
  bleCharacteristic = undefined
  bleValueHandler = undefined
  bleDisconnectHandler = undefined
  if (bleDevice === device) bleDevice = undefined
}

function handleBluetoothDisconnect(device) {
  if (device !== bleDevice) return
  releaseBluetooth(device)
  bluetoothState.status = 'disconnected'
  bluetoothState.telemetry = null
}

async function connectBluetooth() {
  if (bluetoothState.status === 'connected') {
    disconnectBluetooth()
    return
  }
  if (bluetoothState.status === 'connecting') return
  if (!navigator.bluetooth) {
    bluetoothState.status = 'unsupported'
    return
  }

  const attempt = ++connectionAttempt
  bluetoothState.status = 'connecting'
  bluetoothState.error = ''
  try {
    const device = await navigator.bluetooth.requestDevice({
      filters: [{ services: [BLE_SERVICE_UUID] }],
    })
    if (attempt !== connectionAttempt) return
    bleDevice = device
    bluetoothState.deviceName = device.name || 'ESP32'
    bleDisconnectHandler = () => handleBluetoothDisconnect(device)
    device.addEventListener('gattserverdisconnected', bleDisconnectHandler)
    const server = await device.gatt.connect()
    if (attempt !== connectionAttempt) return
    const service = await server.getPrimaryService(BLE_SERVICE_UUID)
    const characteristic = await service.getCharacteristic(BLE_TELEMETRY_UUID)
    if (attempt !== connectionAttempt) return
    bleCharacteristic = characteristic
    bleValueHandler = handleBluetoothValue
    characteristic.addEventListener('characteristicvaluechanged', bleValueHandler)
    await characteristic.startNotifications()
    if (attempt !== connectionAttempt) return
    receiveBluetoothValue(await characteristic.readValue())
    bluetoothState.status = 'connected'
  } catch (error) {
    if (attempt !== connectionAttempt) return
    releaseBluetooth()
    bluetoothState.status = 'error'
    bluetoothState.error = error.name === 'NotFoundError'
      ? '未选择设备，或设备尚未开始广播'
      : '请确认 ESP32 已上电，并使用 HTTPS 或 localhost 页面'
  }
}

function disconnectBluetooth() {
  connectionAttempt += 1
  const device = bleDevice
  releaseBluetooth(device)
  bluetoothState.status = navigator.bluetooth ? 'disconnected' : 'unsupported'
  bluetoothState.telemetry = null
  if (device?.gatt?.connected) device.gatt.disconnect()
}

function switchToSensorMode() {
  bluetoothState.mode = 'sensor'
  bluetoothState.error = ''
  disconnectBluetooth()
  close()
}

function close() {
  dialog.value?.close()
}

defineExpose({ open, switchToSensorMode })

onUnmounted(() => {
  bluetoothState.mode = 'sensor'
  disconnectBluetooth()
})
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="bluetooth-dialog" aria-labelledby="bluetooth-title" @cancel.prevent="close">
      <header class="bluetooth-dialog-header">
        <div class="section-title">
          <Bluetooth :size="18" />
          <div>
            <h2 id="bluetooth-title">蓝牙模式</h2>
            <p>连接 ESP32，读数将在监测指标中显示</p>
          </div>
        </div>
        <button type="button" class="icon-button" aria-label="关闭蓝牙模式" @click="close"><X :size="18" /></button>
      </header>

      <div class="bluetooth-dialog-content">
        <div class="bluetooth-device-status" :data-connected="bluetoothState.status === 'connected'" role="status">
          <i class="status-dot"></i>
          <span>{{ bleStatusLabel }}<template v-if="bluetoothState.deviceName"> · {{ bluetoothState.deviceName }}</template></span>
        </div>
        <p class="bluetooth-footnote" role="status">
          {{ bluetoothState.error || '需使用支持 Web Bluetooth 的 Chrome 或 Edge，并从 HTTPS 或 localhost 打开' }}
        </p>
        <div class="bluetooth-dialog-actions">
          <button v-if="bluetoothState.mode === 'bluetooth'" type="button" class="text-button sensor-mode-button"
            @click="switchToSensorMode">切回传感器模式</button>
          <button v-if="bluetoothState.status !== 'unsupported'" type="button" class="secondary-button"
            :disabled="bluetoothState.status === 'connecting'" @click="connectBluetooth">
            <BluetoothConnected v-if="bluetoothState.status === 'connected'" :size="16" />
            <Bluetooth v-else :size="16" />
            {{ bluetoothState.status === 'connected' ? '断开设备' : bluetoothState.status === 'connecting' ? '正在连接…' : '连接 ESP32' }}
          </button>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.bluetooth-dialog {
  width: min(560px, calc(100vw - 24px));
  max-height: calc(100dvh - 32px);
  padding: 0;
  border: 1px solid var(--border);
  border-radius: var(--r-lg);
  background: var(--surface);
  color: var(--ink-2);
  box-shadow: var(--shadow-lg);
}
.bluetooth-dialog::backdrop { background: rgba(18, 40, 31, .5); }
.bluetooth-dialog-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--border);
}
.bluetooth-dialog-header .section-title { align-items: flex-start; }
.bluetooth-dialog-header h2 { color: var(--ink); font-size: var(--text-lg); font-weight: 700; }
.bluetooth-dialog-header p { margin-top: 4px; color: var(--ink-3); font-size: var(--text-xs); }
.bluetooth-dialog-content { display: grid; gap: var(--space-4); padding: var(--space-5); }
.bluetooth-device-status { display: flex; align-items: center; gap: 8px; color: var(--ink-3); font-size: var(--text-sm); }
.bluetooth-device-status .status-dot { background: #c08d3e; }
.bluetooth-device-status[data-connected="true"] .status-dot { background: #4f9a69; }
.bluetooth-footnote { min-height: 1.4em; color: var(--ink-3); font-size: var(--text-xs); line-height: var(--leading-normal); }
.bluetooth-dialog-actions { display: flex; align-items: center; justify-content: flex-end; gap: var(--space-3); }
.sensor-mode-button { margin-right: auto; }
.bluetooth-dialog-actions .secondary-button { display: inline-flex; align-items: center; gap: 7px; }
@media (max-width: 480px) {
  .bluetooth-dialog-header { padding: var(--space-3); }
  .bluetooth-dialog-content { padding: var(--space-3); }
}
</style>
