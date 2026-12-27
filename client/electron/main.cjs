const { app, BrowserWindow, ipcMain } = require('electron')
const fs = require('fs')
const path = require('path')
const { createCoreLink } = require('./core-link.cjs')
const { describeRequest, describeEvent, describeStatus } = require('./activity-log.cjs')

// Nạp client/.env (nếu có) vào process.env. Biến đã đặt sẵn trong terminal được ưu tiên hơn file.
try {
  process.loadEnvFile(path.join(__dirname, '../.env'))
} catch (err) {
  if (err.code !== 'ENOENT') console.error(`[netchat] không đọc được .env: ${err.message}`)
}

// --- Nhiều tài khoản thật trên một máy ---------------------------------------------
// `npm run electron:dev -- --profile=1` đặt userData riêng (localStorage, cache...) và file log khung
// riêng (audit-1.log) cho từng profile. Phải đặt trước khi app 'ready'. protocol-v2.md mục 10.5.
function parseProfile() {
  const arg = process.argv.find((a) => a.startsWith('--profile='))
  const name = arg ? arg.slice('--profile='.length).toLowerCase() : ''
  return /^[a-z0-9_-]{1,32}$/.test(name) ? name : ''
}
const profile = parseProfile()
if (profile) app.setPath('userData', path.join(app.getPath('appData'), `netchat-${profile}`))

// --- Lõi mạng C --------------------------------------------------------------------
// Lõi là chương trình Linux (build trong WSL: `make -C client/native`). Trên Windows, main chạy nó
// qua `wsl.exe --exec <đường dẫn WSL>`; stdin/stdout của wsl.exe chuyển byte nguyên vẹn nên dùng
// được làm pipe nhị phân. Biến môi trường:
//   NETCHAT_CORE      đường dẫn tới lõi (mặc định native/build/netchat-core)
//   NETCHAT_CORE_WSL  = 0 thì chạy thẳng, không qua wsl.exe (Linux/macOS, hoặc đã có lõi native)

/** `C:\x\y` -> `/mnt/c/x/y` (đường dẫn của WSL cho ổ Windows). */
function toWslPath(p) {
  const m = /^([a-zA-Z]):[\\/](.*)$/.exec(p)
  if (!m) return p.replace(/\\/g, '/')
  return `/mnt/${m[1].toLowerCase()}/${m[2].replace(/\\/g, '/')}`
}

function shouldUseWsl() {
  return process.platform === 'win32' && process.env.NETCHAT_CORE_WSL !== '0'
}

function resolveCore() {
  const corePath = process.env.NETCHAT_CORE || path.join(__dirname, '../native/build/netchat-core')
  if (shouldUseWsl()) {
    return { corePath, command: 'wsl.exe', args: ['--exec', toWslPath(corePath)] }
  }
  return { corePath, command: corePath, args: [] }
}

/** Đường dẫn file log cho lõi, theo cách lõi nhìn thấy (đường dẫn WSL nếu lõi chạy trong WSL). */
function resolveLogFile() {
  const file = path.join(__dirname, '..', profile ? `audit-${profile}.log` : 'audit.log') // trong client/
  return shouldUseWsl() ? toWslPath(file) : file
}

/**
 * Địa chỉ server: NETCHAT_SERVER="host[:port]" để nối tới server trên máy khác trong LAN.
 * Không đặt thì để core-link dùng mặc định 127.0.0.1:9000.
 */
function serverAddress() {
  const raw = (process.env.NETCHAT_SERVER || '').trim()
  if (!raw) return {}
  const m = /^([^:\s]+)(?::(\d{1,5}))?$/.exec(raw)
  if (!m) {
    console.error(`[netchat] NETCHAT_SERVER không hợp lệ: "${raw}" (dạng đúng: 192.168.1.25:9000)`)
    return {}
  }
  const port = m[2] ? Number(m[2]) : 9000
  return { host: m[1], port }
}

let win = null
let link = null // link là đối tượng cầu nối giữa Electron main và lõi C

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload)
}

/** Ghi một việc của client; lõi chưa chạy thì in thẳng ra terminal. */
function logActivity(text) {
  if (text && !link.log(text)) console.log(text)
}

// Dòng khung TX/RX chỉ nằm trong file log, giống terminal của server.
const FRAME_LINE = / conn=\d+ (TX|RX|DROP) seq=/

function setupCoreLink() {
  const core = resolveCore()
  if (!fs.existsSync(core.corePath)) {
    console.error(
      `[netchat] không thấy lõi mạng tại ${core.corePath}\n` +
        '          build lõi trong WSL:  wsl -e bash -lc "cd /mnt/c/<đường dẫn repo>/client/native && make"',
    )
  }
  const logFile = resolveLogFile()
  const shownPath = path.join(__dirname, '..', path.basename(logFile))
  console.log(`[netchat] log chi tiết: ${shownPath}`)
  link = createCoreLink({
    command: core.command,
    args: core.args,
    logFile,
    onEvent: (evt) => {
      logActivity(describeEvent(evt))
      send('netchat:event', evt)
    },
    onStatus: (s) => {
      logActivity(describeStatus(s))
      send('netchat:status', s)
    },
    onAudit: (line) => {
      if (!FRAME_LINE.test(line)) console.log(line)
    },
    onLog: (line) => {
      // wsl.exe than phiền về biến PATH của Windows không dịch được; không phải lỗi của lõi.
      if (!line.includes('Failed to translate')) console.log('[netchat]', line)
    },
  })

  // Renderer chỉ gọi những kênh này qua preload; không có quyền ra mạng.
  ipcMain.handle('netchat:connect', (_e, opts) => link.connect({ ...serverAddress(), ...opts }))
  ipcMain.handle('netchat:disconnect', () => link.disconnect())
  ipcMain.handle('netchat:session', () => link.getSession())
  ipcMain.handle('netchat:request', async (_e, type, data) => {
    const user = link.getSession()?.username // lấy trước: LOGOUT xóa phiên
    const result = await link.request(type, data)
    logActivity(describeRequest(type, data, result, user))
    return result
  })
  // Renderer đã đăng ký nghe event: phát bù các EVT_* tới sớm (nhất là EVT_OFFLINE_MSGS).
  ipcMain.on('netchat:listening', (_e, on) => link.setListening(on === true))
}

// Tiêu đề cửa sổ (hiện ở taskbar và khi rê chuột vào xem trước): thêm số profile để phân biệt các cửa sổ.
const windowTitle = (title) => (profile ? `Profile ${profile} · ${title}` : title)

function createWindow() {
  win = new BrowserWindow({
    width: 1000,
    height: 700,
    title: windowTitle('net-chat'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  // `<title>` trong index.html sẽ ghi đè title của cửa sổ khi trang tải xong: tự đặt lại để vẫn có số profile.
  win.on('page-title-updated', (event, title) => {
    event.preventDefault()
    win.setTitle(windowTitle(title))
  })
  // Tải lại trang (F5) thì các hàm nghe cũ mất; event tới trong lúc đó được giữ lại cho trang mới.
  win.webContents.on('did-start-loading', () => link?.setListening(false))

  if (process.env.ELECTRON_DEV) {
    win.loadURL('http://localhost:5173')
  } else {
    win.loadFile(path.join(__dirname, '../dist/index.html')) // Vite: ../dist/index.html
  }
}

app.whenReady().then(() => {
  setupCoreLink()
  createWindow()
})

app.on('before-quit', () => link?.stop())

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit()
})
