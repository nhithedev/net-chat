// Cây cầu duy nhất giữa giao diện và Electron main (protocol-v2.md mục 10.4).
// Chỉ phơi các hàm dưới đây, không phơi ipcRenderer thô.
const { contextBridge, ipcRenderer } = require('electron')

function subscribe(channel, cb) {
  const handler = (_e, payload) => cb(payload)
  ipcRenderer.on(channel, handler)
  return () => ipcRenderer.removeListener(channel, handler)
}

// Số hàm đang nghe EVT_*; main chỉ giữ event lại khi không còn ai nghe (ví dụ giữa hai lần đăng nhập,
// lúc màn chat đã gỡ và chưa dựng lại).
let eventListeners = 0

contextBridge.exposeInMainWorld('netchat', {
  connect: (opts) => ipcRenderer.invoke('netchat:connect', opts),
  disconnect: () => ipcRenderer.invoke('netchat:disconnect'),
  request: (type, data) => ipcRenderer.invoke('netchat:request', type, data),
  getSession: () => ipcRenderer.invoke('netchat:session'),
  onEvent: (cb) => {
    const off = subscribe('netchat:event', cb)
    // Báo main có người nghe: các EVT_* tới trước đó (EVT_OFFLINE_MSGS đến ngay sau LOGIN_RES, lúc
    // màn chat chưa dựng xong) được phát bù. IPC này tới main sau khi cả lượt hook đã đăng ký xong.
    eventListeners++
    ipcRenderer.send('netchat:listening', true)
    let done = false
    return () => {
      if (done) return
      done = true
      off()
      if (--eventListeners === 0) ipcRenderer.send('netchat:listening', false)
    }
  },
  onStatus: (cb) => subscribe('netchat:status', cb),
  onAudit: (cb) => subscribe('netchat:audit', cb),
})
