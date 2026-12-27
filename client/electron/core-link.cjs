// Cầu nối giữa Electron main và lõi mạng C (protocol-v2.md mục 10.3, 10.4).
//
// - Khởi chạy `netchat-core` làm tiến trình con (trên Windows là `wsl.exe --exec <lõi>`, xem main.cjs),
//   nói chuyện qua stdin/stdout.
// - Pipe là luồng byte nên dùng khung  [uint32 BE length][uint8 kind][body]
//   (length = 1 + độ dài body), tự ghép/tách như với TCP.
// - Giữ bảng  id -> Promise  để trả response về đúng chỗ gọi; message không có
//   id khớp (EVT_*) được chuyển lên giao diện qua onEvent.
// - EVT_* tới khi renderer chưa nghe (ví dụ EVT_OFFLINE_MSGS đến ngay sau LOGIN_RES, trước khi màn chat
//   dựng xong) được giữ lại (tối đa 200) và phát khi renderer đăng ký nghe (setListening).
// - Token phiên: LOGIN thành công thì main đưa token cho lõi (set_session) để lõi tự
//   RESUME khi rớt mạng, rồi bỏ token khỏi kết quả trả cho giao diện (token chỉ nằm
//   ở main và lõi, protocol-v2 4.6). LOGOUT thành công hoặc disconnect thì xóa token và đóng kết nối.
// File này KHÔNG mở socket: mọi việc mạng do lõi C làm.
const { spawn } = require('child_process')

const K_SEND = 0x01
const K_CTRL = 0x02
const K_RECV = 0x81
const K_STATUS = 0x82
const K_AUDIT = 0x84 // một dòng log khung (văn bản thường, không phải JSON)

// Lần đầu `wsl.exe` có thể mất vài giây để khởi động WSL.
const CONNECT_TIMEOUT_MS = 15000
const REQUEST_TIMEOUT_MS = 10000
const EVENT_BACKLOG = 200

const NOT_CONNECTED = { ok: false, error: { code: -1, message: 'Chưa kết nối tới máy chủ' } }
const CONNECTION_LOST = { ok: false, error: { code: -2, message: 'Mất kết nối tới máy chủ' } }
const TIMEOUT = { ok: false, error: { code: -3, message: 'Máy chủ không phản hồi' } }

// Lý do `closed` của lõi -> câu báo cho người dùng khi connect() thất bại.
const CLOSED_MESSAGES = {
  core_missing: 'Không chạy được lõi mạng (thiếu wsl.exe hoặc chưa build netchat-core: make -C client/native)',
  core_exit: 'Lõi mạng thoát ngay khi khởi động (chưa build netchat-core trong WSL?)',
  connect_failed: 'Không kết nối được máy chủ (đã chạy server chưa?)',
}

function createCoreLink({ command, args = [], logFile, onEvent, onStatus, onAudit, onLog }) {
  let core = null
  let rx = Buffer.alloc(0)
  let state = 'closed' // connecting | open | reconnecting | closed
  let nextId = 1
  const pending = new Map() // id -> { type, resolve, timer }
  let waiters = [] // đang chờ kết quả của connect()
  let session = null // người đang đăng nhập; renderer hỏi lại sau khi tải lại trang (F5)
  let listening = false
  let backlog = []

  function emitEvent(msg) {
    if (listening) {
      onEvent?.(msg)
      return
    }
    backlog.push(msg)
    if (backlog.length > EVENT_BACKLOG) backlog.shift()
  }

  /** Renderer báo đã (chưa) có hàm nghe EVT_*; có thì phát bù những gì đã giữ. */
  function setListening(on) {
    listening = on
    if (!on) return
    const q = backlog
    backlog = []
    q.forEach((m) => onEvent?.(m))
  }

  function setState(next, reason) {
    onStatus?.({ state: next, reason }) // giao diện thấy cả 'restored'
    // 'restored' chỉ là mốc báo; ngay sau đó lõi báo 'open'.
    state = next === 'restored' ? 'open' : next
    if (state === 'closed') {
      session = null
      backlog = [] // event của phiên đã đóng không còn ý nghĩa với phiên sau
    }
    if (state === 'open' || state === 'closed') {
      const w = waiters
      waiters = []
      w.forEach((fn) => fn(state, reason))
    }
    // Request đang bay chắc chắn mất: response (nếu có) không còn đường về.
    if (state === 'closed' || state === 'reconnecting') failAllPending()
  }

  function failAllPending() {
    for (const [id, p] of pending) {
      clearTimeout(p.timer)
      p.resolve(CONNECTION_LOST)
      pending.delete(id)
    }
  }

  function writeFrame(kind, bodyObj) {
    if (!core) return
    const body = Buffer.from(JSON.stringify(bodyObj), 'utf8')
    const head = Buffer.alloc(5)
    head.writeUInt32BE(1 + body.length, 0)
    head.writeUInt8(kind, 4)
    core.stdin.write(Buffer.concat([head, body]))
  }

  function handleFrame(kind, text) {
    if (kind === K_AUDIT) {
      onAudit?.(text)
      return
    }
    let msg
    try {
      msg = JSON.parse(text)
    } catch {
      onLog?.('core gửi JSON hỏng: ' + text.slice(0, 80))
      return
    }
    if (kind === K_STATUS) {
      setState(msg.state, msg.reason)
    } else if (kind === K_RECV) {
      const p = msg.id !== undefined ? pending.get(msg.id) : undefined
      if (p) {
        clearTimeout(p.timer)
        pending.delete(msg.id)
        if (msg.ok) {
          const data = { ...(msg.data ?? {}) }
          if (p.type === 'LOGIN' && typeof data.token === 'string') {
            writeFrame(K_CTRL, { cmd: 'set_session', token: data.token })
            delete data.token
            session = { username: data.username, display_name: data.display_name }
          } else if (p.type === 'UPDATE_PROFILE' && session && typeof data.display_name === 'string') {
            session = { ...session, display_name: data.display_name }
          } else if (p.type === 'LOGOUT') {
            session = null
            // Lệnh close xóa token ở lõi và đóng ngay, để màn đăng nhập kế tiếp
            // luôn mở kết nối mới thay vì dùng lại kết nối server sắp đóng.
            writeFrame(K_CTRL, { cmd: 'close' })
          }
          p.resolve({ ok: true, data })
        } else {
          p.resolve({ ok: false, error: msg.error })
        }
      } else if (typeof msg.type === 'string' && msg.type.startsWith('EVT_')) {
        if (msg.type === 'EVT_KICKED' && msg.data?.reason === 'login_elsewhere') session = null
        emitEvent(msg)
      }
      // PONG và response muộn (đã quá hạn) bị bỏ qua.
    }
  }

  // Ghép khung từ stdout của lõi: một lần 'data' có thể chứa nhiều khung hoặc nửa khung.
  function onCoreData(chunk) {
    rx = Buffer.concat([rx, chunk])
    while (rx.length >= 4) {
      const len = rx.readUInt32BE(0)
      if (rx.length < 4 + len) return
      const kind = rx.readUInt8(4)
      const text = rx.subarray(5, 4 + len).toString('utf8')
      rx = rx.subarray(4 + len)
      handleFrame(kind, text)
    }
  }

  function start() {
    if (core) return
    const child = spawn(command, args, { stdio: ['pipe', 'pipe', 'pipe'], windowsHide: true })
    core = child
    child.stdout.on('data', onCoreData)
    child.stderr.on('data', (d) => onLog?.('core: ' + d.toString().trim()))
    child.stdin.on('error', () => {}) // lõi đã thoát: 'exit' lo phần còn lại
    child.on('error', (err) => {
      onLog?.('không chạy được lõi mạng: ' + err.message)
      if (core === child) core = null
      setState('closed', 'core_missing')
    })
    child.on('exit', (code) => {
      if (core !== child) return // 'error' đã xử lý
      core = null
      rx = Buffer.alloc(0)
      onLog?.('lõi mạng đã thoát (mã ' + code + ')')
      setState('closed', 'core_exit')
    })
  }

  // Kết nối (hoặc dùng lại kết nối đang mở). Trả { ok } hoặc { ok:false, error }.
  function connect({ host = '127.0.0.1', port = 9000 } = {}) {
    start()
    if (!core) return Promise.resolve({ ok: false, error: { code: -4, message: CLOSED_MESSAGES.core_missing } })
    if (state === 'open') return Promise.resolve({ ok: true })
    // Đang tự kết nối lại: chờ kết quả, không mở kết nối mới chen vào.

    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        waiters = waiters.filter((w) => w !== done)
        resolve({ ok: false, error: { code: -3, message: 'Kết nối máy chủ quá hạn' } })
      }, CONNECT_TIMEOUT_MS)
      const done = (s, reason) => {
        clearTimeout(timer)
        resolve(
          s === 'open'
            ? { ok: true }
            : { ok: false, error: { code: -1, message: CLOSED_MESSAGES[reason] ?? 'Không kết nối được máy chủ (' + reason + ')' } },
        )
      }
      waiters.push(done)
      if (state !== 'connecting' && state !== 'reconnecting') {
        writeFrame(K_CTRL, { cmd: 'connect', host, port, log_file: logFile })
      }
    })
  }

  function disconnect() {
    session = null
    if (core && state !== 'closed') writeFrame(K_CTRL, { cmd: 'close' })
    return Promise.resolve()
  }

  function request(type, data) {
    if (!core || state !== 'open') return Promise.resolve(NOT_CONNECTED)
    const id = 'c-' + nextId++
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        pending.delete(id)
        resolve(TIMEOUT)
      }, REQUEST_TIMEOUT_MS)
      pending.set(id, { type, resolve, timer })
      writeFrame(K_SEND, data === undefined ? { type, id } : { type, id, data })
    })
  }

  function stop() {
    if (core) {
      core.stdin.end() // lõi tự thoát khi stdin đóng
      core = null
    }
  }

  /** Ghi một dòng hoạt động vào log của lõi; dòng quay về qua onAudit. false = lõi không chạy. */
  function log(text) {
    if (!core) return false
    writeFrame(K_CTRL, { cmd: 'log', text })
    return true
  }

  return { connect, disconnect, request, stop, log, setListening, getState: () => state, getSession: () => session }
}

module.exports = { createCoreLink }
