import { reactive } from 'vue'

const supportsBluetooth = typeof navigator !== 'undefined' && Boolean(navigator.bluetooth)

export const bluetoothState = reactive({
  mode: 'sensor',
  status: supportsBluetooth ? 'disconnected' : 'unsupported',
  deviceName: '',
  error: '',
  telemetry: null,
})
