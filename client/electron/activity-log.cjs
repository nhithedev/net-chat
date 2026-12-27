// Mô tả việc client làm thành một dòng log, cùng kiểu với net_log của server (protocol-v2.md mục 9.6).
// Chỉ ghi tên đăng nhập và id; không bao giờ ghi mật khẩu, token hay nội dung tin nhắn.

const SENT = {
  REGISTER: ['đăng ký', (d) => `user=${d.username}`],
  LOGIN: ['đăng nhập', (d) => `user=${d.username}`],
  LOGOUT: ['đăng xuất'],
  CHANGE_PASSWORD: ['đổi mật khẩu'],
  UPDATE_PROFILE: ['đổi tên hiển thị'],
  FRIEND_REQUEST: ['mời kết bạn', (d) => `tới ${d.to}`],
  FRIEND_ACCEPT: ['chấp nhận kết bạn', (d) => `của ${d.from}`],
  FRIEND_REJECT: ['từ chối kết bạn', (d) => `của ${d.from}`],
  FRIEND_REMOVE: ['hủy kết bạn', (d) => `với ${d.username}`],
  FRIEND_LIST: ['xem danh sách bạn bè', (d, r) => (r.friends ? `bạn=${r.friends.length} (online=${r.friends.filter((f) => f.online).length})` : '')],
  USER_SEARCH: ['tìm người dùng', (d, r) => (r.total !== undefined ? `số kết quả=${r.total}` : '')],
  CHAT_OPEN: ['mở chat', (d, r) => `với ${d.with}` + (r.history ? `, lịch sử ${r.history.length} tin` : '')],
  GROUP_LIST: ['xem danh sách nhóm', (d, r) => (r.groups ? `nhóm=${r.groups.length} lời mời=${r.invites.length}` : '')],
  GROUP_MEMBERS: ['xem thành viên nhóm', (d, r) => `group_id=${d.group_id}` + (r.members ? ` số người=${r.members.length}` : '')],
  GROUP_HISTORY: ['xem lịch sử nhóm', (d, r) => `group_id=${d.group_id}` + (r.history ? ` số tin=${r.history.length}` : '')],
  MSG_SEND: ['gửi tin nhắn', (d, r) => `tới ${d.to}` + (r.msg_id ? ` msg_id=${r.msg_id} ${r.delivered ? '(đã giao)' : '(lưu offline)'}` : '')],
  CHAT_CLOSE: ['dừng chat', (d) => `với ${d.with}`],
  OFFLINE_ACK: ['xác nhận đã nhận tin offline', (d) => `up_to=${d.up_to_msg_id}`],
  GROUP_CREATE: ['tạo nhóm', (d, r) => (r.group_id ? `group_id=${r.group_id}` : '')],
  GROUP_INVITE: ['mời vào nhóm', (d) => `group_id=${d.group_id} mời ${d.username}`],
  GROUP_ACCEPT: ['vào nhóm', (d) => `group_id=${d.group_id}`],
  GROUP_DECLINE: ['từ chối lời mời nhóm', (d) => `group_id=${d.group_id}`],
  GROUP_KICK: ['đuổi khỏi nhóm', (d) => `group_id=${d.group_id} user=${d.username}`],
  GROUP_LEAVE: ['rời nhóm', (d) => `group_id=${d.group_id}`],
  GROUP_MSG_SEND: ['gửi tin nhóm', (d, r) => `group_id=${d.group_id}` + (r.msg_id ? ` msg_id=${r.msg_id}` : '')],
}

const RECEIVED = {
  EVT_KICKED: (d) => `bị đá: ${d.reason}`,
  EVT_MSG: (d) => `nhận tin nhắn từ ${d.from} msg_id=${d.msg_id}`,
  EVT_OFFLINE_MSGS: (d) => (d.messages?.length ? `nhận tin offline, số tin=${d.messages.length}` : ''),
  EVT_USER_ONLINE: (d) => `bạn ${d.username} online`,
  EVT_USER_OFFLINE: (d) => `bạn ${d.username} offline`,
  EVT_PEER_DISCONNECTED: (d) => `người đang chat ${d.username} đã ngắt kết nối`,
  EVT_FRIEND_REQUEST: (d) => `nhận lời mời kết bạn từ ${d.from}`,
  EVT_FRIEND_ACCEPTED: (d) => `${d.username} chấp nhận kết bạn`,
  EVT_FRIEND_REJECTED: (d) => `${d.username} từ chối kết bạn`,
  EVT_FRIEND_REMOVED: (d) => `${d.username} hủy kết bạn`,
  EVT_CHAT_CLOSED: (d) => `${d.username} dừng chat`,
  EVT_GROUP_INVITE: (d) => `nhận lời mời nhóm group_id=${d.group_id} từ ${d.from}`,
  EVT_GROUP_JOINED: (d) => `${d.username} vào nhóm group_id=${d.group_id}`,
  EVT_GROUP_LEFT: (d) => `${d.username} rời nhóm group_id=${d.group_id}`,
  EVT_GROUP_KICKED: (d) => `bị đuổi khỏi nhóm group_id=${d.group_id}`,
  EVT_GROUP_MSG: (d) => `nhận tin nhóm group_id=${d.group_id} msg_id=${d.msg_id}`,
}

/** Một request đã có kết quả. `user` là người đang đăng nhập (nếu có). */
let lastOnline = ''

function describeRequest(type, data, result, user) {
  if (type === 'ONLINE_LIST' && result.ok) {
    // Giao diện hỏi lại mỗi 5 giây: chỉ ghi khi danh sách đổi.
    const names = (result.data?.users ?? []).map((u) => u.username).join(', ')
    if (names === lastOnline) return ''
    lastOnline = names
    return `${user ?? ''}: người đang online: ${names}`
  }
  const [label, detail] = SENT[type] ?? [`gọi ${type}`]
  const extra = detail ? detail(data ?? {}, result.data ?? {}) : ''
  const who = user && type !== 'LOGIN' && type !== 'REGISTER' ? `${user}: ` : ''
  const line = `${who}${label}${extra ? ' ' + extra : ''}`
  if (result.ok) return line
  return `${line} -> thất bại: ${result.error?.message ?? 'không rõ'} (mã ${result.error?.code})`
}

/** EVT_* từ server; '' = không cần ghi (batch tin offline rỗng). */
function describeEvent({ type, data }) {
  return RECEIVED[type]?.(data ?? {}) ?? ''
}

function describeStatus({ state, reason }) {
  if (state === 'reconnecting') return 'mất kết nối, đang nối lại'
  if (state === 'restored') return 'đã khôi phục phiên'
  if (state === 'closed') return `đã đóng kết nối${reason ? ` (${reason})` : ''}`
  return ''
}

module.exports = { describeRequest, describeEvent, describeStatus }
