// Lưu lượng thật (request/response, EVT_*, STATUS, dòng audit của lõi) -> sự kiện hoạt động.
// Hàm thuần, không phụ thuộc React để test bằng Node (client/tests/contract/activity.test.ts).
// Tên sự kiện và dòng server tương ứng: lib/activityEvents.json. Không bao giờ ghi nội dung tin.
import type { ActivityEvent, LogDetail } from '../types/domain.ts'
import { ErrorCode } from '../types/protocol.ts'

export type Traffic = {
  type: string
  data?: Record<string, unknown>
  result: { ok: true; data?: unknown } | { ok: false; error: { code: number } }
}

export type Draft = {
  event: ActivityEvent
  dir?: 'sent' | 'received'
  username?: string
  connId?: number
  detail?: LogDetail
}

type Bag = Record<string, unknown>
const bag = (value: unknown): Bag => (value && typeof value === 'object' ? (value as Bag) : {})
const text = (value: unknown): string | undefined => (typeof value === 'string' ? value : undefined)

// Giữ các khóa có giá trị (chuỗi/số); bỏ undefined để detail gọn.
function pick(source: Bag, keys: Record<string, string>): LogDetail {
  const out: LogDetail = {}
  for (const [from, to] of Object.entries(keys)) {
    const value = source[from]
    if (typeof value === 'string' || typeof value === 'number') out[to] = value
  }
  return out
}

/** Một request đã có kết quả (LOGIN, FRIEND_REQUEST, GROUP_CREATE...). null = server không ghi hoạt động nào. */
export function fromRequest({ type, data, result }: Traffic): Draft | null {
  const sent = bag(data)
  const body = result.ok ? bag(result.data) : {}
  if (!result.ok) {
    const code = result.error.code
    if (code === ErrorCode.Protocol) return { event: 'protocol_error' }
    switch (type) {
      case 'REGISTER':
        return code === ErrorCode.AlreadyExists || code === ErrorCode.Internal
          ? { event: 'register_fail', username: text(sent.username), detail: { code } }
          : null
      case 'LOGIN':
        return code === ErrorCode.UserNotFound || code === ErrorCode.WrongPassword
          ? { event: 'login_fail', username: text(sent.username), detail: { code } }
          : null
      case 'CHANGE_PASSWORD':
        return code === ErrorCode.WrongPassword ? { event: 'change_password_fail', detail: { code } } : null
      default:
        return null
    }
  }

  const ok = (event: ActivityEvent, detail?: LogDetail, username?: string): Draft => ({ event, dir: 'sent', detail, username })
  switch (type) {
    case 'REGISTER':
      return ok('register', undefined, text(sent.username))
    case 'LOGIN':
      return ok('login_ok', undefined, text(body.username) ?? text(sent.username))
    case 'LOGOUT':
      return ok('logout')
    case 'CHANGE_PASSWORD':
      return ok('change_password')
    case 'UPDATE_PROFILE':
      return ok('update_profile')
    case 'FRIEND_REQUEST':
      return ok('friend_request', pick(sent, { to: 'to' }))
    case 'FRIEND_ACCEPT':
      return ok('friend_accept', pick(sent, { from: 'from' }))
    case 'FRIEND_REJECT':
      return ok('friend_reject', pick(sent, { from: 'from' }))
    case 'FRIEND_REMOVE':
      return ok('friend_remove', pick(sent, { username: 'username' }))
    case 'MSG_SEND':
      return ok('msg_send', { ...pick(sent, { to: 'to' }), ...pick(body, { msg_id: 'msg_id' }), delivered: body.delivered ? 1 : 0 })
    case 'CHAT_CLOSE':
      return ok('chat_close', pick(sent, { with: 'with' }))
    case 'OFFLINE_ACK':
      return ok('offline_ack', pick(sent, { up_to_msg_id: 'up_to' }))
    case 'GROUP_CREATE':
      return ok('group_create', pick(body, { group_id: 'group_id' }))
    case 'GROUP_INVITE':
      return ok('group_invite', pick(sent, { group_id: 'group_id', username: 'to' }))
    case 'GROUP_ACCEPT':
      return ok('group_join', pick(sent, { group_id: 'group_id' }))
    case 'GROUP_DECLINE':
      return ok('group_decline', pick(sent, { group_id: 'group_id' }))
    case 'GROUP_KICK':
      return ok('group_kick', pick(sent, { group_id: 'group_id', username: 'username' }))
    case 'GROUP_LEAVE':
      return ok('group_leave', pick(sent, { group_id: 'group_id' }))
    case 'GROUP_MSG_SEND':
      return ok('group_msg_send', { ...pick(sent, { group_id: 'group_id' }), ...pick(body, { msg_id: 'msg_id' }) })
    default:
      return null
  }
}

/** EVT_* do server đẩy xuống. */
export function fromEvent(type: string, raw: unknown): Draft | null {
  const data = bag(raw)
  const received = (event: ActivityEvent, detail?: LogDetail): Draft => ({ event, dir: 'received', detail })
  switch (type) {
    case 'EVT_KICKED': {
      const reason = text(data.reason) ?? 'unknown'
      const event: ActivityEvent =
        reason === 'login_elsewhere' ? 'kicked' : reason === 'timeout' ? 'timeout' : reason === 'protocol_error' ? 'protocol_error' : 'disconnect'
      return received(event, { reason })
    }
    case 'EVT_MSG':
      return received('msg_recv', pick(data, { from: 'from', msg_id: 'msg_id' }))
    case 'EVT_OFFLINE_MSGS': {
      const count = Array.isArray(data.messages) ? data.messages.length : 0
      return count > 0 ? received('offline_deliver', { count }) : null // server chỉ ghi dòng này khi có tin
    }
    case 'EVT_FRIEND_REQUEST':
      return received('friend_request', pick(data, { username: 'from' }))
    case 'EVT_FRIEND_ACCEPTED':
      return received('friend_accept', pick(data, { username: 'by' }))
    case 'EVT_FRIEND_REJECTED':
      return received('friend_reject', pick(data, { username: 'by' }))
    case 'EVT_FRIEND_REMOVED':
      return received('friend_remove', pick(data, { username: 'by' }))
    case 'EVT_CHAT_CLOSED':
      return received('chat_close', pick(data, { username: 'by' }))
    case 'EVT_GROUP_INVITE':
      return received('group_invite', pick(data, { group_id: 'group_id', from: 'from' }))
    case 'EVT_GROUP_JOINED':
      return received('group_join', pick(data, { group_id: 'group_id', username: 'username' }))
    case 'EVT_GROUP_LEFT':
      return received('group_leave', pick(data, { group_id: 'group_id', username: 'username' }))
    case 'EVT_GROUP_KICKED':
      return received('group_kick', pick(data, { group_id: 'group_id' }))
    case 'EVT_GROUP_MSG':
      return received('group_msg_recv', pick(data, { group_id: 'group_id', msg_id: 'msg_id' }))
    default:
      return null
  }
}

/** Trạng thái kết nối của lõi. `authed` = đang có phiên đăng nhập. */
export function fromStatus(state: string, reason: string | undefined, authed: boolean): Draft | null {
  if (!authed) return null
  if (state === 'restored') return { event: 'resume' }
  if (state === 'reconnecting') return { event: 'disconnect', detail: { hold_s: 60 } }
  if (state === 'closed') {
    if (reason === 'token_invalid' || reason === 'resume_timeout') return { event: 'resume_fail', detail: { reason } }
    if (reason === 'client_closed' || reason === 'logout' || reason === 'kicked') return null
    return { event: 'disconnect', detail: reason ? { reason } : undefined }
  }
  return null
}

const HELLO = /conn=(\d+) kết nối tới .*HELLO/
const FRAME_ERROR = /conn=(\d+) lỗi khung nhận/

/** Dòng audit của lõi: HELLO mở một kết nối mới (cho `conn`), lỗi khung là lỗi giao thức. */
export function fromAudit(line: string): Draft | null {
  const hello = HELLO.exec(line)
  if (hello) return { event: 'connect', connId: Number(hello[1]) }
  const frame = FRAME_ERROR.exec(line)
  if (frame) return { event: 'protocol_error', connId: Number(frame[1]), detail: { framing: 1 } }
  return null
}
