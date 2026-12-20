// Quy tắc của server (protocol-v2.md mục 5) mà nhánh giả lập (trình duyệt, không có lõi mạng) phải theo.
// Hàm thuần, không phụ thuộc React: client/tests/contract/rules.test.ts kiểm từng quy tắc theo bảng lỗi của protocol,
// và server/tests/integration.py kiểm chính các quy tắc đó trên server thật. Mock lệch thì test này đỏ.
import { ErrorCode, Limits } from '../types/protocol.ts'

export const TEXT_MAX_BYTES = 4000

export type Failure = { code: number }
const fail = (code: number): Failure => ({ code })

/** FRIEND_REQUEST: tự mời mình = BAD_REQUEST; không tồn tại = NOT_FOUND; đã là bạn / đã có lời mời (cả chiều ngược) = ALREADY_EXISTS. */
export function friendRequestError(
  me: string,
  to: string,
  known: { directory: string[]; friends: string[]; pendingIn: string[]; pendingOut: string[] },
): Failure | null {
  if (to === me) return fail(ErrorCode.BadRequest)
  if (!known.directory.includes(to)) return fail(ErrorCode.NotFound)
  if ([...known.friends, ...known.pendingIn, ...known.pendingOut].includes(to)) return fail(ErrorCode.AlreadyExists)
  return null
}

/** USER_SEARCH: `query` quá 30 ký tự, `limit` ngoài 1..50 hoặc `offset` âm / không nguyên = BAD_REQUEST. */
export function userSearchError(query: string, limit: number, offset: number): Failure | null {
  if ([...query].length > Limits.searchQueryMax) return fail(ErrorCode.BadRequest)
  if (!Number.isInteger(limit) || limit < 1 || limit > Limits.searchLimitMax) return fail(ErrorCode.BadRequest)
  if (!Number.isInteger(offset) || offset < 0) return fail(ErrorCode.BadRequest)
  return null
}

/**
 * USER_SEARCH: tìm trong mọi user đã đăng ký (không riêng người đang online), trừ chính mình. Khớp khi username
 * hoặc display_name chứa `query` (không phân biệt hoa thường; rỗng = khớp hết). Thứ tự: trùng hẳn username, rồi
 * username bắt đầu bằng `query`, rồi theo username tăng dần. `total` là số người khớp, không tính phân trang.
 */
export function searchDirectory<T extends { username: string; displayName: string }>(
  me: string,
  query: string,
  directory: T[],
  offset: number,
  limit: number,
): { users: T[]; total: number } {
  const needle = query.toLowerCase()
  const rank = (user: T) => (user.username === needle ? 0 : user.username.startsWith(needle) ? 1 : 2)
  const matches = directory
    .filter((user) => user.username !== me)
    .filter((user) => user.username.includes(needle) || user.displayName.toLowerCase().includes(needle))
    .sort((a, b) => rank(a) - rank(b) || (a.username < b.username ? -1 : a.username > b.username ? 1 : 0))
  return { users: matches.slice(offset, offset + limit), total: matches.length }
}

/** MSG_SEND, theo thứ tự của server: rỗng/quá dài/người nhận → BAD_REQUEST, TOO_LARGE, NOT_FOUND, NOT_FRIENDS. */
export function messageError(text: string, peer: { exists: boolean; isFriend: boolean }): Failure | null {
  const bytes = new TextEncoder().encode(text).length
  if (bytes > TEXT_MAX_BYTES) return fail(ErrorCode.TooLarge)
  if (bytes === 0) return fail(ErrorCode.BadRequest)
  if (!peer.exists) return fail(ErrorCode.NotFound)
  if (!peer.isFriend) return fail(ErrorCode.NotFriends)
  return null
}

/** `delivered` của MSG_SEND_RES: true chỉ khi người nhận đang có kết nối; không thì tin được lưu offline. */
export const isDelivered = (recipientOnline: boolean): boolean => recipientOnline

/** GROUP_INVITE: NOT_MEMBER → NOT_FOUND → NOT_FRIENDS → TOO_LARGE (đủ 100, tính cả người đang được mời) → ALREADY_EXISTS. */
export function groupInviteError(args: {
  callerIsMember: boolean
  targetExists: boolean
  targetIsFriend: boolean
  memberCount: number
  pendingInvites: number
  targetIsMemberOrInvited: boolean
}): Failure | null {
  if (!args.callerIsMember) return fail(ErrorCode.NotMember)
  if (!args.targetExists) return fail(ErrorCode.NotFound)
  if (!args.targetIsFriend) return fail(ErrorCode.NotFriends)
  if (args.memberCount + args.pendingInvites >= Limits.groupMembersMax) return fail(ErrorCode.TooLarge)
  if (args.targetIsMemberOrInvited) return fail(ErrorCode.AlreadyExists)
  return null
}

/** GROUP_KICK: không phải thành viên = NOT_MEMBER; không phải owner = PERMISSION; tự đuổi mình = BAD_REQUEST; người kia không ở trong nhóm = NOT_FOUND. */
export function groupKickError(me: string, owner: string, target: string, memberUsernames: string[]): Failure | null {
  if (target === me) return fail(ErrorCode.BadRequest)
  if (!memberUsernames.includes(me)) return fail(ErrorCode.NotMember)
  if (me !== owner) return fail(ErrorCode.Permission)
  if (!memberUsernames.includes(target)) return fail(ErrorCode.NotFound)
  return null
}

/** Owner mới sau khi `leaver` rời/bị đuổi: owner rời thì chuyển cho thành viên vào sớm nhất (`members` theo thứ tự vào nhóm). null = nhóm hết người. */
export function ownerAfterLeave(owner: string, members: string[], leaver: string): string | null {
  const remaining = members.filter((username) => username !== leaver)
  if (remaining.length === 0) return null
  return leaver === owner ? remaining[0] : owner
}

/** Chia tin offline thành các batch: tối đa 100 tin và ~60000 byte JSON mỗi batch (mục 5.6, 7). */
export const OFFLINE_BATCH_BYTES = 60000
export function offlineBatches<T extends { text: string }>(messages: T[]): T[][] {
  const batches: T[][] = []
  let current: T[] = []
  let bytes = 2
  for (const message of messages) {
    const size = new TextEncoder().encode(message.text).length + 120 // phần còn lại của một tin trong JSON
    if (current.length > 0 && (current.length >= Limits.offlineBatchMax || bytes + size > OFFLINE_BATCH_BYTES)) {
      batches.push(current)
      current = []
      bytes = 2
    }
    current.push(message)
    bytes += size
  }
  if (current.length > 0) batches.push(current)
  return batches
}
