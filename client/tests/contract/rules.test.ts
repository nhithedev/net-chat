// Nhánh giả lập (trình duyệt) phải theo đúng quy tắc của server. Mỗi test dẫn một dòng trong protocol-v2.md;
// server/tests/integration.py kiểm cùng các quy tắc đó trên server thật, nên mock lệch khỏi protocol thì test này đỏ.
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  friendRequestError,
  groupInviteError,
  groupKickError,
  isDelivered,
  messageError,
  offlineBatches,
  ownerAfterLeave,
  searchDirectory,
  TEXT_MAX_BYTES,
  userSearchError,
} from '../../src/mocks/rules.ts'

const ERR = { BadRequest: 1, Permission: 3, NotFriends: 4, NotMember: 5, AlreadyExists: 6, NotFound: 7, TooLarge: 8 }
const code = (failure: { code: number } | null) => failure?.code ?? null

const known = { directory: ['an', 'binh', 'chi', 'dung'], friends: ['binh'], pendingIn: ['chi'], pendingOut: ['dung'] }

test('mục 5.3 FRIEND_REQUEST: tự mời mình = BAD_REQUEST', () => assert.equal(code(friendRequestError('an', 'an', known)), ERR.BadRequest))
test('mục 5.3 FRIEND_REQUEST: người không tồn tại = NOT_FOUND', () => assert.equal(code(friendRequestError('an', 'zz', known)), ERR.NotFound))
test('mục 5.3 FRIEND_REQUEST: đã là bạn = ALREADY_EXISTS', () => assert.equal(code(friendRequestError('an', 'binh', known)), ERR.AlreadyExists))
test('mục 5.3 FRIEND_REQUEST: đã mời rồi = ALREADY_EXISTS', () => assert.equal(code(friendRequestError('an', 'dung', known)), ERR.AlreadyExists))
test('mục 5.3 FRIEND_REQUEST: người kia đã mời mình (chiều ngược) = ALREADY_EXISTS', () => assert.equal(code(friendRequestError('an', 'chi', known)), ERR.AlreadyExists))
test('mục 5.3 FRIEND_REQUEST: mời người lạ hợp lệ', () => assert.equal(friendRequestError('an', 'eva', { ...known, directory: [...known.directory, 'eva'] }), null))

// USER_SEARCH (mục 5.2): các test này phản chiếu UserSearchTest trong server/tests/integration.py.
const people = [
  { username: 'an', displayName: 'An Trần' },
  { username: 'annex', displayName: 'Annex' },
  { username: 'ann', displayName: 'Ann Lê' },
  { username: 'binh', displayName: 'Bình Nguyễn' },
  { username: 'zed', displayName: 'ann' }, // chỉ khớp "ann" qua display_name
]
const found = (query: string, offset = 0, limit = 20) => searchDirectory('an', query, people, offset, limit).users.map((user) => user.username)

test('mục 5.2 USER_SEARCH: không trả chính mình; query rỗng = mọi người', () => assert.deepEqual(found(''), ['annex', 'ann', 'binh', 'zed'].sort()))
test('mục 5.2 USER_SEARCH: khớp username hoặc display_name, không phân biệt hoa thường, kể cả có dấu', () => {
  assert.deepEqual(found('NGUYỄN'), ['binh'])
  assert.deepEqual(found('ANN'), ['ann', 'annex', 'zed'])
})
test('mục 5.2 USER_SEARCH: thứ tự trùng hẳn username, tiền tố username, rồi theo username', () => assert.deepEqual(found('ann'), ['ann', 'annex', 'zed']))
test('mục 5.2 USER_SEARCH: phân trang theo offset/limit, total là số người khớp', () => {
  assert.deepEqual(found('', 0, 2), ['annex', 'ann'].sort())
  assert.deepEqual(found('', 3, 2), ['zed'])
  assert.equal(searchDirectory('an', '', people, 3, 2).total, 4)
  assert.deepEqual(searchDirectory('an', '', people, 100, 2), { users: [], total: 4 })
})
test('mục 5.2 USER_SEARCH: ký tự đại diện của SQL chỉ là ký tự thường', () => {
  assert.equal(searchDirectory('an', '%', people, 0, 20).total, 0)
  assert.equal(searchDirectory('an', '_', people, 0, 20).total, 0)
})
test('mục 5.2 USER_SEARCH: tham số sai = BAD_REQUEST', () => {
  assert.equal(code(userSearchError('x'.repeat(30), 50, 0)), null)
  assert.equal(code(userSearchError('ộ'.repeat(30), 1, 0)), null) // 30 ký tự, không phải 30 byte
  assert.equal(code(userSearchError('x'.repeat(31), 20, 0)), ERR.BadRequest)
  assert.equal(code(userSearchError('', 0, 0)), ERR.BadRequest)
  assert.equal(code(userSearchError('', 51, 0)), ERR.BadRequest)
  assert.equal(code(userSearchError('', 20, -1)), ERR.BadRequest)
  assert.equal(code(userSearchError('', 20, 1.5)), ERR.BadRequest)
})

const friend = { exists: true, isFriend: true }
test('mục 5.4 MSG_SEND: thứ tự kiểm tra rỗng/quá dài/không tồn tại/không phải bạn', () => {
  assert.equal(code(messageError('x'.repeat(TEXT_MAX_BYTES + 1), { exists: false, isFriend: false })), ERR.TooLarge) // TOO_LARGE trước NOT_FOUND
  assert.equal(code(messageError('', { exists: false, isFriend: false })), ERR.BadRequest) // rỗng trước NOT_FOUND
  assert.equal(code(messageError('chào', { exists: false, isFriend: false })), ERR.NotFound)
  assert.equal(code(messageError('chào', { exists: true, isFriend: false })), ERR.NotFriends)
  assert.equal(messageError('chào', friend), null)
})
test('mục 7: giới hạn tin tính theo byte, không theo ký tự', () => {
  assert.equal(messageError('x'.repeat(TEXT_MAX_BYTES), friend), null)
  assert.equal(code(messageError('ê'.repeat(TEXT_MAX_BYTES / 2 + 1), friend)), ERR.TooLarge) // mỗi "ê" 2 byte
})
test('mục 5.6 MSG_SEND_RES.delivered: chỉ true khi người nhận đang có kết nối', () => {
  assert.equal(isDelivered(true), true)
  assert.equal(isDelivered(false), false)
})

const invite = { callerIsMember: true, targetExists: true, targetIsFriend: true, memberCount: 3, pendingInvites: 0, targetIsMemberOrInvited: false }
test('mục 5.5 GROUP_INVITE: bảng lỗi theo đúng thứ tự', () => {
  assert.equal(code(groupInviteError({ ...invite, callerIsMember: false, targetExists: false })), ERR.NotMember)
  assert.equal(code(groupInviteError({ ...invite, targetExists: false, targetIsFriend: false })), ERR.NotFound)
  assert.equal(code(groupInviteError({ ...invite, targetIsFriend: false })), ERR.NotFriends) // người lạ bị từ chối
  assert.equal(code(groupInviteError({ ...invite, memberCount: 100, targetIsMemberOrInvited: true })), ERR.TooLarge) // đủ 100 kiểm tra trước ALREADY_EXISTS
  assert.equal(code(groupInviteError({ ...invite, targetIsMemberOrInvited: true })), ERR.AlreadyExists)
  assert.equal(groupInviteError(invite), null)
})
test('mục 5.5 GROUP_INVITE: 100 người tính cả người đang được mời', () => {
  assert.equal(code(groupInviteError({ ...invite, memberCount: 98, pendingInvites: 2 })), ERR.TooLarge)
  assert.equal(groupInviteError({ ...invite, memberCount: 98, pendingInvites: 1 }), null)
})

test('mục 5.5 GROUP_KICK: chỉ owner; tự đuổi mình = BAD_REQUEST; người ngoài nhóm = NOT_FOUND', () => {
  const members = ['an', 'binh', 'chi']
  assert.equal(code(groupKickError('an', 'an', 'an', members)), ERR.BadRequest)
  assert.equal(code(groupKickError('zz', 'an', 'binh', members)), ERR.NotMember)
  assert.equal(code(groupKickError('binh', 'an', 'chi', members)), ERR.Permission)
  assert.equal(code(groupKickError('an', 'an', 'zz', members)), ERR.NotFound)
  assert.equal(groupKickError('an', 'an', 'binh', members), null)
})

test('mục 5.5: owner rời thì owner = thành viên vào sớm nhất; người thường rời thì giữ nguyên; hết người = xóa nhóm', () => {
  assert.equal(ownerAfterLeave('an', ['an', 'binh', 'chi'], 'an'), 'binh')
  assert.equal(ownerAfterLeave('an', ['an', 'binh', 'chi'], 'chi'), 'an')
  assert.equal(ownerAfterLeave('an', ['an'], 'an'), null)
})

test('mục 5.6: batch offline ≤ 100 tin', () => {
  const messages = Array.from({ length: 137 }, (_, index) => ({ text: `tin ${index}` }))
  const batches = offlineBatches(messages)
  assert.deepEqual(batches.map((batch) => batch.length), [100, 37])
  assert.deepEqual(batches.flat(), messages) // thứ tự giữ nguyên
})
test('mục 5.6: batch offline ≤ ~60000 byte, tin dài làm batch ngắn hơn 100 tin', () => {
  const messages = Array.from({ length: 30 }, () => ({ text: 'x'.repeat(TEXT_MAX_BYTES) }))
  const batches = offlineBatches(messages)
  assert.ok(batches.length > 1)
  for (const batch of batches) assert.ok(batch.length < 100 && batch.length * (TEXT_MAX_BYTES + 120) <= 60000 + TEXT_MAX_BYTES + 120)
  assert.equal(batches.flat().length, 30)
})
