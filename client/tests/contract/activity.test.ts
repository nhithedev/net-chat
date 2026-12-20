// Log hoạt động: lưu lượng -> sự kiện (lib/activityMap.ts) phải khớp bảng duy nhất lib/activityEvents.json.
// Chạy: npm run test:contract  (Node 22, --experimental-strip-types). Phần đối chiếu với mã server: tools/audit/activity_check.py.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { fromAudit, fromEvent, fromRequest, fromStatus, type Draft, type Traffic } from '../../src/lib/activityMap.ts'

const table = JSON.parse(readFileSync(new URL('../../src/lib/activityEvents.json', import.meta.url), 'utf8')) as {
  events: Record<string, { label: string; tone: string; server?: string[]; clientOnly?: boolean }>
}

const ok = (type: string, data: Record<string, unknown> = {}, body: unknown = {}): Traffic => ({ type, data, result: { ok: true, data: body } })
const err = (type: string, code: number, data: Record<string, unknown> = {}): Traffic => ({ type, data, result: { ok: false, error: { code } } })

type Case = { name: string; draft: Draft | null; expect: Partial<Draft> | null }
const cases: Case[] = [
  { name: 'REGISTER ok', draft: fromRequest(ok('REGISTER', { username: 'an', password: 'x' })), expect: { event: 'register', username: 'an', dir: 'sent' } },
  { name: 'REGISTER trùng', draft: fromRequest(err('REGISTER', 6, { username: 'an' })), expect: { event: 'register_fail', username: 'an' } },
  { name: 'LOGIN ok', draft: fromRequest(ok('LOGIN', { username: 'An' }, { username: 'an', display_name: 'An' })), expect: { event: 'login_ok', username: 'an' } },
  { name: 'LOGIN không có user', draft: fromRequest(err('LOGIN', 1001, { username: 'zz' })), expect: { event: 'login_fail', username: 'zz', detail: { code: 1001 } } },
  { name: 'LOGIN sai mật khẩu', draft: fromRequest(err('LOGIN', 1002, { username: 'an' })), expect: { event: 'login_fail', detail: { code: 1002 } } },
  { name: 'LOGIN sai định dạng: server không ghi', draft: fromRequest(err('LOGIN', 1, { username: '!' })), expect: null },
  { name: 'LOGOUT', draft: fromRequest(ok('LOGOUT')), expect: { event: 'logout' } },
  { name: 'CHANGE_PASSWORD ok', draft: fromRequest(ok('CHANGE_PASSWORD', { old_password: 'a', new_password: 'b' })), expect: { event: 'change_password' } },
  { name: 'CHANGE_PASSWORD sai mật khẩu cũ', draft: fromRequest(err('CHANGE_PASSWORD', 1002)), expect: { event: 'change_password_fail' } },
  { name: 'CHANGE_PASSWORD mật khẩu mới ngắn: server không ghi', draft: fromRequest(err('CHANGE_PASSWORD', 1)), expect: null },
  { name: 'UPDATE_PROFILE', draft: fromRequest(ok('UPDATE_PROFILE', { display_name: 'X' }, { display_name: 'X' })), expect: { event: 'update_profile' } },
  { name: 'FRIEND_REQUEST', draft: fromRequest(ok('FRIEND_REQUEST', { to: 'binh' })), expect: { event: 'friend_request', dir: 'sent', detail: { to: 'binh' } } },
  { name: 'FRIEND_REQUEST lỗi: không ghi', draft: fromRequest(err('FRIEND_REQUEST', 6, { to: 'binh' })), expect: null },
  { name: 'FRIEND_ACCEPT', draft: fromRequest(ok('FRIEND_ACCEPT', { from: 'an' })), expect: { event: 'friend_accept', detail: { from: 'an' } } },
  { name: 'FRIEND_REJECT', draft: fromRequest(ok('FRIEND_REJECT', { from: 'an' })), expect: { event: 'friend_reject' } },
  { name: 'FRIEND_REMOVE', draft: fromRequest(ok('FRIEND_REMOVE', { username: 'an' })), expect: { event: 'friend_remove' } },
  { name: 'MSG_SEND delivered', draft: fromRequest(ok('MSG_SEND', { to: 'binh', text: 'bí mật' }, { msg_id: 7, ts: 1, delivered: true })), expect: { event: 'msg_send', detail: { to: 'binh', msg_id: 7, delivered: 1 } } },
  { name: 'MSG_SEND offline', draft: fromRequest(ok('MSG_SEND', { to: 'binh', text: 'bí mật' }, { msg_id: 8, ts: 1, delivered: false })), expect: { event: 'msg_send', detail: { to: 'binh', msg_id: 8, delivered: 0 } } },
  { name: 'CHAT_CLOSE', draft: fromRequest(ok('CHAT_CLOSE', { with: 'binh' })), expect: { event: 'chat_close' } },
  { name: 'OFFLINE_ACK', draft: fromRequest(ok('OFFLINE_ACK', { up_to_msg_id: 43 })), expect: { event: 'offline_ack', detail: { up_to: 43 } } },
  { name: 'GROUP_CREATE', draft: fromRequest(ok('GROUP_CREATE', { name: 'Nhóm' }, { group_id: 5 })), expect: { event: 'group_create', detail: { group_id: 5 } } },
  { name: 'GROUP_INVITE', draft: fromRequest(ok('GROUP_INVITE', { group_id: 5, username: 'binh' })), expect: { event: 'group_invite', detail: { group_id: 5, to: 'binh' } } },
  { name: 'GROUP_ACCEPT', draft: fromRequest(ok('GROUP_ACCEPT', { group_id: 5 })), expect: { event: 'group_join' } },
  { name: 'GROUP_DECLINE', draft: fromRequest(ok('GROUP_DECLINE', { group_id: 5 })), expect: { event: 'group_decline' } },
  { name: 'GROUP_KICK', draft: fromRequest(ok('GROUP_KICK', { group_id: 5, username: 'binh' })), expect: { event: 'group_kick', detail: { group_id: 5, username: 'binh' } } },
  { name: 'GROUP_LEAVE', draft: fromRequest(ok('GROUP_LEAVE', { group_id: 5 })), expect: { event: 'group_leave' } },
  { name: 'GROUP_MSG_SEND', draft: fromRequest(ok('GROUP_MSG_SEND', { group_id: 5, text: 'bí mật' }, { msg_id: 9, ts: 1 })), expect: { event: 'group_msg_send', detail: { group_id: 5, msg_id: 9 } } },
  { name: 'ERR_PROTOCOL', draft: fromRequest(err('MSG_SEND', 10)), expect: { event: 'protocol_error' } },
  { name: 'request không có dòng hoạt động (FRIEND_LIST)', draft: fromRequest(ok('FRIEND_LIST')), expect: null },
  { name: 'request không có dòng hoạt động (USER_SEARCH)', draft: fromRequest(ok('USER_SEARCH', { query: 'an', limit: 5, offset: 0 }, { users: [], total: 0 })), expect: null },
  { name: 'EVT_KICKED login_elsewhere', draft: fromEvent('EVT_KICKED', { reason: 'login_elsewhere' }), expect: { event: 'kicked', dir: 'received', detail: { reason: 'login_elsewhere' } } },
  { name: 'EVT_KICKED timeout', draft: fromEvent('EVT_KICKED', { reason: 'timeout' }), expect: { event: 'timeout' } },
  { name: 'EVT_KICKED protocol_error', draft: fromEvent('EVT_KICKED', { reason: 'protocol_error' }), expect: { event: 'protocol_error' } },
  { name: 'EVT_KICKED server_shutdown', draft: fromEvent('EVT_KICKED', { reason: 'server_shutdown' }), expect: { event: 'disconnect' } },
  { name: 'EVT_MSG', draft: fromEvent('EVT_MSG', { msg_id: 3, from: 'binh', text: 'bí mật', ts: 1 }), expect: { event: 'msg_recv', dir: 'received', detail: { from: 'binh', msg_id: 3 } } },
  { name: 'EVT_OFFLINE_MSGS có tin', draft: fromEvent('EVT_OFFLINE_MSGS', { messages: [{ msg_id: 1 }, { msg_id: 2 }] }), expect: { event: 'offline_deliver', detail: { count: 2 } } },
  { name: 'EVT_OFFLINE_MSGS rỗng: server không ghi', draft: fromEvent('EVT_OFFLINE_MSGS', { messages: [] }), expect: null },
  { name: 'EVT_FRIEND_REQUEST', draft: fromEvent('EVT_FRIEND_REQUEST', { username: 'binh' }), expect: { event: 'friend_request', dir: 'received' } },
  { name: 'EVT_GROUP_MSG', draft: fromEvent('EVT_GROUP_MSG', { group_id: 5, msg_id: 4, from: 'x', text: 'bí mật' }), expect: { event: 'group_msg_recv', detail: { group_id: 5, msg_id: 4 } } },
  { name: 'EVT_GROUP_KICKED', draft: fromEvent('EVT_GROUP_KICKED', { group_id: 5 }), expect: { event: 'group_kick', dir: 'received' } },
  { name: 'EVT_USER_ONLINE: không phải hoạt động của client', draft: fromEvent('EVT_USER_ONLINE', { username: 'a' }), expect: null },
  { name: 'STATUS restored', draft: fromStatus('restored', undefined, true), expect: { event: 'resume' } },
  { name: 'STATUS reconnecting', draft: fromStatus('reconnecting', undefined, true), expect: { event: 'disconnect' } },
  { name: 'STATUS reconnecting khi chưa đăng nhập', draft: fromStatus('reconnecting', undefined, false), expect: null },
  { name: 'STATUS closed token_invalid', draft: fromStatus('closed', 'token_invalid', true), expect: { event: 'resume_fail' } },
  { name: 'STATUS closed resume_timeout', draft: fromStatus('closed', 'resume_timeout', true), expect: { event: 'resume_fail' } },
  { name: 'STATUS closed do đăng xuất', draft: fromStatus('closed', 'logout', true), expect: null },
  { name: 'audit HELLO', draft: fromAudit('2026-12-20 10:00:00.000 conn=17 kết nối tới 127.0.0.1:9000, HELLO enc=caesar ping_ms=15000'), expect: { event: 'connect', connId: 17 } },
  { name: 'audit lỗi khung', draft: fromAudit('2026-12-20 10:00:00.000 conn=17 lỗi khung nhận (length ngoài 1..65536), đóng !!'), expect: { event: 'protocol_error', connId: 17 } },
  { name: 'audit TX: không phải hoạt động', draft: fromAudit('2026-12-20 10:00:00.000 conn=17 TX seq=3 ack=2 len=9 type=LOGIN'), expect: null },
]

for (const { name, draft, expect } of cases) {
  test(`ánh xạ: ${name}`, () => {
    if (expect === null) return assert.equal(draft, null)
    assert.ok(draft, 'phải có sự kiện')
    for (const [key, value] of Object.entries(expect)) {
      assert.deepEqual(draft[key as keyof Draft], value, key)
    }
  })
}

test('mọi sự kiện trong bảng đều được ánh xạ tạo ra ít nhất một lần (và ngược lại)', () => {
  const produced = new Set(cases.flatMap(({ draft }) => (draft ? [draft.event] : [])))
  assert.deepEqual([...produced].sort(), Object.keys(table.events).sort())
})

test('bảng: mỗi sự kiện có nhãn, màu hợp lệ và hoặc dòng server hoặc clientOnly', () => {
  for (const [name, row] of Object.entries(table.events)) {
    assert.ok(row.label, `${name}: thiếu label`)
    assert.ok(['neutral', 'info', 'warning', 'danger'].includes(row.tone), `${name}: tone`)
    assert.ok(row.clientOnly ? !row.server : (row.server?.length ?? 0) > 0, `${name}: cần server[] hoặc clientOnly`)
  }
})

test('không bao giờ ghi nội dung tin', () => {
  const secrets = cases.filter(({ draft }) => draft).map(({ draft }) => JSON.stringify(draft))
  assert.ok(secrets.every((text) => !text.includes('bí mật')))
})
