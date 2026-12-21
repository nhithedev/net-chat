// Kiểu dữ liệu phía giao diện, bám schema.sql và protocol-v2.md.
// UI dùng camelCase; protocol dùng snake_case (display_name...).

import type activityEvents from '../lib/activityEvents.json'
import type { ErrorCodeValue } from './protocol'

export interface User {
  username: string
  displayName: string // protocol-v2.md chỉ có username + display_name (không có bio, avatar, last-seen)
}

export interface Friend extends User {
  online: boolean
}

// Quan hệ của người dùng hiện tại với một user khác (friendships + friend_requests).
export type Relation = 'friend' | 'pending_out' | 'pending_in' | 'none'

// Một kết quả của USER_SEARCH: online và quan hệ tính tại thời điểm tìm.
export interface SearchUser extends Friend {
  relation: Relation
}

export type UserSearchResult =
  | { ok: true; users: SearchUser[]; total: number } // total = số người khớp, không tính phân trang
  | { ok: false; error?: string }

export type UserSearchFn = (query: string, offset: number, limit: number) => Promise<UserSearchResult>

// Chỉ dùng cho mock đăng nhập: server thật không bao giờ trả mật khẩu.
export interface Account extends User {
  password: string
}

// conversations.id của type = 'group'.
export interface Group {
  groupId: number
  name: string
  owner: string
}

export type GroupMember = Friend

// Số thành viên suy ra từ GROUP_MEMBERS, không có trong GROUP_LIST.
export interface GroupView extends Group {
  memberCount: number
}

export interface GroupInvite {
  groupId: number
  name: string
  from: string // display_name người mời
  fromUsername: string
}

// number = msg_id do server cấp; string = id tạm phía client (tin đang gửi, tin hệ thống).
export type MessageId = number | string

export interface UserMessage {
  system?: false
  msgId: MessageId
  from: string
  displayName?: string
  text: string
  ts: number // Unix epoch mili-giây
  delivered: boolean
  sending?: boolean
  failed?: boolean // server từ chối hoặc không gửi được
}

export interface SystemMessage {
  system: true
  msgId: MessageId
  text: string
}

export type ChatMessage = UserMessage | SystemMessage

export type PeerStatus = 'ok' | 'disconnected'

interface ConversationBase {
  key: string
  title: string
  subtitle?: string
  peerStatus: PeerStatus
  unread: number // ext: suy ra từ conversation_members.last_read_msg_id
  loading?: boolean
  messages: ChatMessage[]
}

export interface DmConversation extends ConversationBase {
  kind: 'dm'
  username: string
  online: boolean
  isFriend?: boolean // suy ra từ danh sách bạn bè; false = hiện badge "Chưa kết bạn"
}

export interface GroupConversation extends ConversationBase {
  kind: 'group'
  groupId: number
  memberCount?: number // số thành viên đã biết (kể cả mình), điền khi hiển thị
}

export interface GroupInviteConversation extends ConversationBase {
  kind: 'groupInvite'
  groupId: number
}

export type Conversation = DmConversation | GroupConversation | GroupInviteConversation

export interface ConversationSummary {
  key: string
  name: string
  preview: string
  ts?: number
  unread: number
  online?: boolean // chỉ có ở hội thoại 1-1
  group?: true // nhóm chat
  memberCount?: number // chỉ có ở nhóm: số thành viên đã biết, kể cả mình
  isFriend?: boolean // chỉ có ở hội thoại 1-1
}

// Tên sự kiện lấy từ bảng duy nhất lib/activityEvents.json (khớp các dòng hoạt động của server, protocol-v2.md mục 9.6).
export type ActivityEvent = keyof typeof activityEvents.events

export type LogDetail = Record<string, string | number> // chỉ mã/id, không bao giờ có nội dung tin

export interface ActivityLogEntry {
  id: number
  ts: number // epoch ms
  connId?: number // conn_id do Server C cấp (lấy từ dòng HELLO của lõi), khớp conn=<n> trong server.log
  username?: string
  event: ActivityEvent
  dir?: 'sent' | 'received' // sent = việc chính client này làm; received = nhận EVT_* từ server
  detail?: LogDetail
}

// messages = chat 1-1 và nhóm chung một danh sách; discover = người đang online trong hệ thống.
export type Tab = 'messages' | 'friends' | 'discover'
export type FriendFilter = 'all' | 'requests' | 'sent'
export type ConnectionStatus = 'connecting' | 'open' | 'reconnecting' | 'restored' | 'closed'

export interface Toast {
  id: string
  kind: 'info' | 'error'
  text: string
}

export type ActionResult =
  | { ok: true }
  | { ok: false; code?: ErrorCodeValue | 'self'; error?: string }

export type PasswordChangeResult =
  | { ok: true }
  | { ok: false; code: 'wrong_password' | 'weak_password' | 'mismatch' | 'failed'; error?: string }
