import { useMemo, useRef, useState } from 'react'
import { addUnique, removeBy } from '../lib/list'
import { withNotice } from '../lib/notice'
import {
  demoConversations,
  demoFriends,
  demoGroups,
  demoInvites,
  demoMembers,
  demoOfflineCount,
  demoOfflineHasMore,
  demoPendingIn,
  userDirectory,
} from '../mocks/chat'
import {
  friendRequestError,
  groupInviteError,
  groupKickError,
  isDelivered,
  messageError,
  ownerAfterLeave,
  searchDirectory,
  userSearchError,
  type Failure,
} from '../mocks/rules.ts'
import { describeError } from '../lib/errors'
import { ErrorCode, Limits, type ErrorCodeValue } from '../types/protocol'
import type {
  Account,
  ActionResult,
  ChatMessage,
  ConnectionStatus,
  Conversation,
  ConversationSummary,
  Friend,
  FriendFilter,
  Relation,
  Group,
  GroupInvite,
  GroupInviteConversation,
  GroupMember,
  GroupView,
  SystemMessage,
  Tab,
  User,
  UserMessage,
  UserSearchResult,
} from '../types/domain'
import { hasServer, publishEvent, simulate } from '../lib/netchat'
import useServerChat from './useServerChat'
import useServerGroups from './useServerGroups'
import useToasts from './useToasts'

// Popup thông tin độc lập với hội thoại đang mở: xem info không làm đổi hội thoại.
export type InfoTarget = { kind: 'user'; username: string } | { kind: 'group'; groupId: number }

type ConversationPatch = Partial<Pick<Conversation, 'unread' | 'loading' | 'messages'>>

// Các hằng dưới đây chỉ là độ trễ giả của nhánh trình duyệt (server thật trả lời theo mạng).
const LOAD_HISTORY_MS = 500
const SEND_ACK_MS = 700
const INVITE_ACCEPT_MS = 2500

let localCounter = 0
const localId = (prefix: string) => `${prefix}-${Date.now()}-${++localCounter}`

const dmKey = (username: string) => `dm:${username}`
const groupKey = (groupId: number) => `group:${groupId}`
const systemMessage = (text: string): SystemMessage => ({ system: true, msgId: localId('system'), text })

function lastUserMessage(conversation: Conversation): UserMessage | undefined {
  return conversation.messages.findLast((message): message is UserMessage => !message.system)
}

function buildInviteConversation(invite: GroupInvite): GroupInviteConversation {
  return {
    key: `invite:${invite.groupId}`,
    kind: 'groupInvite',
    groupId: invite.groupId,
    title: invite.name,
    subtitle: `${invite.from} đã mời bạn`,
    peerStatus: 'ok',
    unread: 0,
    messages: [
      systemMessage(`${invite.from} đã gửi lời mời vào nhóm`),
      {
        msgId: localId('invite'),
        from: invite.fromUsername,
        displayName: invite.from,
        text: 'Tham gia cùng mọi người nhé. Các tin nhắn mới sẽ xuất hiện sau khi bạn chấp nhận.',
        ts: Date.now(),
        delivered: true,
      },
    ],
  }
}

// State của màn chat. Trong Electron (live) bạn bè, chat 1-1, nhóm và tin offline đi qua server thật
// (useServerChat, useServerGroups). Trên trình duyệt chạy nhánh giả lập bên dưới theo cùng quy tắc của
// server (mocks/rules.ts) và báo lại bằng simulate() để log hoạt động giống hệt.
export default function useChatPrototype(currentUser: Account, connectionStatus: ConnectionStatus = 'open') {
  const live = hasServer()
  const hasDemoData = !live && currentUser.username === 'demo'
  const demo = <T,>(value: T, empty: T) => (hasDemoData ? value : empty)

  const [tab, setTabState] = useState<Tab>('messages')
  const tabRef = useRef<Tab>('messages')
  const [search, setSearch] = useState('')
  const [friendFilter, setFriendFilter] = useState<FriendFilter>('all')
  const [activeKey, setActiveKey] = useState<string | null>(null)
  const [activeInvite, setActiveInvite] = useState<GroupInvite | null>(null)
  const [infoTarget, setInfoTarget] = useState<InfoTarget | null>(null)
  const [friends, setFriends] = useState<Friend[]>(() => demo(demoFriends, []))
  const [pendingIn, setPendingIn] = useState<Friend[]>(() => demo(demoPendingIn, []))
  const [pendingOut, setPendingOut] = useState<Friend[]>([])
  const [groups, setGroups] = useState<Group[]>(() => demo(demoGroups, []))
  const [members, setMembers] = useState<Record<number, GroupMember[]>>(() => demo(demoMembers, {}))
  const [conversations, setConversations] = useState<Record<string, Conversation>>(() => demo(demoConversations, {}))
  const [invites, setInvites] = useState<GroupInvite[]>(() => demo(demoInvites, []))
  const [kickedGroup, setKickedGroup] = useState<Group | null>(null)
  const [presenceUsers, setPresenceUsers] = useState<Friend[]>(() =>
    live ? [] : userDirectory.filter((user) => user.username !== currentUser.username),
  )
  const [offlineCount, setOfflineCount] = useState(() => demo(demoOfflineCount, 0))
  const [offlineHasMore, setOfflineHasMore] = useState(() => hasDemoData && demoOfflineHasMore)
  const { toasts, addToast, dismissToast } = useToasts()
  const nextGroupId = useRef(1000) // mock: id nhóm thay cho group_id server cấp
  const pendingInvites = useRef(new Map<number, Set<string>>()) // mock: người đã được mời, chưa trả lời
  const names = useRef(new Map<string, string>()) // username -> display_name đã biết (live)

  const isOnline = (username: string, fallback = false) =>
    (live ? friends.find((user) => user.username === username)?.online : undefined) ??
    presenceUsers.find((user) => user.username === username)?.online ??
    fallback

  // Ô tìm kiếm áp dụng cho từng tab: đổi tab (kể cả do mở chat từ tab khác) thì xóa từ khóa, nếu không tab đích
  // bị lọc bởi từ khóa của tab cũ. Ở lại cùng tab thì giữ từ khóa để chọn tiếp kết quả khác.
  function setTab(next: Tab) {
    if (tabRef.current !== next) setSearch('')
    tabRef.current = next
    setTabState(next)
  }

  const relationOf = (username: string): Relation => {
    if (friends.some((user) => user.username === username)) return 'friend'
    if (pendingOut.some((user) => user.username === username)) return 'pending_out'
    if (pendingIn.some((user) => user.username === username)) return 'pending_in'
    return 'none'
  }

  const showConversation = (key: string) => {
    setActiveInvite(null)
    setActiveKey(key)
    setInfoTarget(null)
    setTab('messages')
  }

  const server = useServerChat({
    live,
    me: currentUser.username,
    names,
    activeKey,
    conversations,
    setFriends,
    setPendingIn,
    setPendingOut,
    setOnlineUsers: setPresenceUsers,
    setConversations,
    setOfflineCount,
    setOfflineHasMore,
    groupTitle: (groupId) => groups.find((group) => group.groupId === groupId)?.name ?? `Nhóm ${groupId}`,
    showConversation,
    closeInfo: () => setInfoTarget(null),
    addToast,
  })

  const serverGroups = useServerGroups({
    live,
    me: { username: currentUser.username, displayName: currentUser.displayName },
    names,
    activeKey,
    activeInvite,
    groups,
    conversations,
    setGroups,
    setMembers,
    setInvites,
    setConversations,
    setKickedGroup,
    showConversation,
    clearActive: () => {
      setActiveKey(null)
      setActiveInvite(null)
    },
    leaveToTab: (next) => leaveToTab(next),
    addToast,
  })

  const inviteConversation = useMemo(
    () => (activeInvite ? buildInviteConversation(activeInvite) : null),
    [activeInvite],
  )

  const storedConversation = activeKey ? conversations[activeKey] ?? null : null
  const baseConversation = inviteConversation ?? storedConversation
  let activeConversation: Conversation | null = baseConversation
  if (baseConversation?.kind === 'group') {
    const memberCount = members[baseConversation.groupId]?.length ?? 0
    activeConversation = { ...baseConversation, subtitle: `${memberCount} thành viên`, memberCount }
  } else if (baseConversation?.kind === 'dm') {
    activeConversation = { ...baseConversation, online: isOnline(baseConversation.username, baseConversation.online), isFriend: relationOf(baseConversation.username) === 'friend' }
  }

  const groupViews: GroupView[] = groups.map((group) => ({
    ...group,
    memberCount: members[group.groupId]?.length ?? 0,
  }))

  // Chat 1-1 và nhóm chung một danh sách. Server thật chỉ có "cuộc trò chuyện" của nhóm sau khi mở nó hoặc nhận tin,
  // nên nhóm đã vào mà chưa có thì thêm từ danh sách nhóm. Mới nhất lên đầu; chưa có tin thì xuống cuối, xếp theo tên.
  const conversationList = [
    ...Object.values(conversations).map((conversation): ConversationSummary => {
      const last = lastUserMessage(conversation)
      return {
        key: conversation.key,
        name: conversation.title,
        preview: last?.text || 'Chưa có tin nhắn',
        ts: last?.ts,
        unread: conversation.unread,
        online: conversation.kind === 'dm' ? isOnline(conversation.username, conversation.online) : undefined,
        isFriend: conversation.kind === 'dm' ? relationOf(conversation.username) === 'friend' : undefined,
        group: conversation.kind === 'group' || undefined,
        memberCount: conversation.kind === 'group' ? members[conversation.groupId]?.length : undefined,
      }
    }),
    ...groups
      .filter((group) => !conversations[groupKey(group.groupId)])
      .map((group): ConversationSummary => ({ key: groupKey(group.groupId), name: group.name, preview: 'Chưa có tin nhắn', unread: 0, group: true, memberCount: members[group.groupId]?.length })),
  ].sort((a, b) => (b.ts ?? 0) - (a.ts ?? 0) || a.name.localeCompare(b.name, 'vi'))

  // Chấm online của thành viên nhóm lấy từ danh sách người online (vòng hỏi ONLINE_LIST), không có event riêng cho nhóm.
  // Server chỉ gửi EVT_USER_ONLINE/OFFLINE cho bạn bè nên không dựa vào đó được.
  const membersView: Record<number, GroupMember[]> = live
    ? Object.fromEntries(
        Object.entries(members).map(([id, list]) => [
          id,
          list.map((member) => ({
            ...member,
            online: member.username === currentUser.username || presenceUsers.some((user) => user.username === member.username && user.online),
          })),
        ]),
      )
    : members

  const activeGroupId = activeConversation?.kind === 'group' ? activeConversation.groupId : null
  const activeGroupMembers = activeGroupId ? members[activeGroupId] ?? [] : []

  // Server chỉ cho mời bạn bè (ERR_NOT_FRIENDS): chỉ liệt kê bạn bè chưa ở trong nhóm, cả người đang offline.
  const inviteCandidates = friends
    .filter((user) => !activeGroupMembers.some((member) => member.username === user.username))
    .map((user) => ({ ...user, isFriend: true }))

  // ---- helpers cập nhật state -------------------------------------------

  function patchConversation(key: string, patch: ConversationPatch | ((conversation: Conversation) => ConversationPatch)) {
    setConversations((current) => {
      const conversation = current[key]
      if (!conversation) return current
      return { ...current, [key]: { ...conversation, ...(typeof patch === 'function' ? patch(conversation) : patch) } }
    })
  }

  function appendMessage(key: string, message: ChatMessage) {
    patchConversation(key, (conversation) => ({ messages: [...conversation.messages, message] }))
  }

  function changeTab(next: Tab) {
    setTab(next)
  }

  function leaveToTab(next: Tab) {
    setActiveKey(null)
    setInfoTarget(null)
    setTab(next)
  }

  // Hủy kết bạn: đóng popup thông tin; cuộc chat (nếu có) giữ nguyên vì vẫn nhắn được.
  function afterFriendRemoved() {
    setInfoTarget(null)
  }

  function openConversationKey(key: string, seed?: Conversation) {
    const conversation = conversations[key] ?? seed
    if (!conversation) return
    acknowledgeOffline(conversation.unread)
    setConversations((current) => ({ ...current, [key]: { ...(current[key] ?? conversation), unread: 0, loading: true } }))
    setActiveInvite(null)
    setActiveKey(key)
    setInfoTarget(null)
    setTab('messages')
    window.setTimeout(() => patchConversation(key, { loading: false }), LOAD_HISTORY_MS)
  }

  // ---- hội thoại ---------------------------------------------------------

  function openConversation(item: ConversationSummary) {
    const group = groups.find((entry) => groupKey(entry.groupId) === item.key)
    if (group && !conversations[item.key]) return openGroup(group) // nhóm chưa có cuộc trò chuyện: tạo khi mở
    if (live && (server.openDm(item.key) || serverGroups.openByKey(item.key))) return
    openConversationKey(item.key)
  }

  function openFriend(friend: Friend) {
    if (live) return server.openFriend(friend)
    openConversationKey(dmKey(friend.username), {
      key: dmKey(friend.username),
      kind: 'dm',
      title: friend.displayName,
      username: friend.username,
      online: friend.online,
      peerStatus: friend.online ? 'ok' : 'disconnected',
      unread: 0,
      messages: [],
    })
  }

  // Chỉ mở popup; người dùng chọn "Nhắn tin" trong popup mới chuyển sang chat.
  function openFriendInfo(friend: Friend) {
    setInfoTarget({ kind: 'user', username: friend.username })
  }

  function openInfo() {
    if (activeConversation?.kind === 'dm') setInfoTarget({ kind: 'user', username: activeConversation.username })
    else if (activeConversation?.kind === 'group') setInfoTarget({ kind: 'group', groupId: activeConversation.groupId })
  }

  function openGroup(group: Group) {
    if (live) return serverGroups.openGroup(group)
    openConversationKey(groupKey(group.groupId), {
      key: groupKey(group.groupId),
      kind: 'group',
      groupId: group.groupId,
      title: group.name,
      peerStatus: 'ok',
      unread: 0,
      messages: [],
    })
  }

  function openGroupInvite(invite: GroupInvite) {
    setActiveInvite(invite)
    setActiveKey(`invite:${invite.groupId}`)
    setInfoTarget(null)
    setTab('messages')
  }

  function closeConversation() {
    if (live && activeKey) server.closeChat(activeKey)
    setActiveKey(null)
    setActiveInvite(null)
  }

  function sendMessage(text: string) {
    if (!activeKey || !conversations[activeKey]) return
    const key = activeKey
    const target = conversations[key]
    if (live && target.kind === 'dm') {
      void server.send(key, target.username, text)
      return
    }
    if (live && target.kind === 'group') {
      void serverGroups.send(key, target.groupId, text)
      return
    }
    const conversation = conversations[key]
    const sending = connectionStatus === 'open'
    const message: UserMessage = {
      msgId: localId('local'),
      from: currentUser.username,
      text,
      ts: Date.now(),
      delivered: false,
      sending,
    }
    appendMessage(key, message)
    if (!sending) return

    const resolve = (change: Partial<UserMessage>) =>
      patchConversation(key, (current) => ({
        messages: current.messages.map((item) => (!item.system && item.msgId === message.msgId ? { ...item, ...change } : item)),
      }))
    window.setTimeout(() => {
      if (conversation.kind === 'dm') {
        const failure = messageError(text, { exists: true })
        if (failure) {
          resolve({ sending: false, failed: true })
          return addToast(describeError({ code: failure.code, message: '' }), 'error')
        }
        // Như MSG_SEND_RES: delivered chỉ true khi người nhận đang có kết nối, không thì tin nằm chờ ở server.
        const delivered = isDelivered(isOnline(conversation.username, conversation.online))
        resolve({ sending: false, delivered })
        simulate('MSG_SEND', { to: conversation.username, text }, { ok: true, data: { msg_id: message.msgId, ts: message.ts, delivered } })
      } else if (conversation.kind === 'group') {
        resolve({ sending: false, delivered: true }) // nhóm: ok nghĩa là đã lưu và đẩy cho thành viên online
        simulate('GROUP_MSG_SEND', { group_id: conversation.groupId, text }, { ok: true, data: { msg_id: message.msgId } })
      }
    }, SEND_ACK_MS)
  }

  // ---- bạn bè ------------------------------------------------------------

  function acceptFriend(user: Friend) {
    setPendingIn((current) => removeBy(current, (item) => item.username, user.username))
    setFriends((current) => addUnique(current, user, (item) => item.username))
    simulate('FRIEND_ACCEPT', { from: user.username })
    addToast(`${user.displayName} đã trở thành bạn bè.`)
  }

  function rejectFriend(user: Friend) {
    setPendingIn((current) => removeBy(current, (item) => item.username, user.username))
    simulate('FRIEND_REJECT', { from: user.username })
  }

  // Giả lập bạn bè lên/xuống mạng (thay cho EVT_USER_ONLINE/OFFLINE).
  function setUserPresence(username: string, online: boolean) {
    const setOnline = (list: Friend[]) => list.map((user) => (user.username === username ? { ...user, online } : user))
    setPresenceUsers(setOnline)
    setFriends(setOnline)
    const user = presenceUsers.find((item) => item.username === username)
    // Như EVT_PEER_DISCONNECTED: ghi một dòng vào chat 1-1 nếu đã có tin.
    if (!online && user) patchConversation(dmKey(username), (conversation) => withNotice(conversation, `${user.displayName} đã ngắt kết nối`))
    // EVT_USER_ONLINE chỉ gửi cho bạn bè (protocol-v2.md mục 5.2).
    if (online && user && friends.some((friend) => friend.username === username)) addToast(`${user.displayName} đang online.`)
  }

  function sendFriendRequest(username: string): ActionResult {
    const to = username.trim().toLowerCase()
    const failure = friendRequestError(currentUser.username, to, {
      directory: userDirectory.map((item) => item.username),
      friends: friends.map((item) => item.username),
      pendingIn: pendingIn.map((item) => item.username),
      pendingOut: pendingOut.map((item) => item.username),
    })
    if (failure) {
      simulate('FRIEND_REQUEST', { to }, { ok: false, error: { code: failure.code } })
      // Server trả BadRequest cho "tự mời mình" và cho username sai định dạng; giao diện hiểu là 'self'/"không tìm thấy".
      return { ok: false, code: to === currentUser.username ? 'self' : (failure.code as ErrorCodeValue) }
    }
    const user = userDirectory.find((item) => item.username === to) as Friend
    setPendingOut((current) => [...current, user])
    simulate('FRIEND_REQUEST', { to })
    addToast(`Đã gửi lời mời kết bạn tới ${user.displayName}.`)
    return { ok: true }
  }

  // USER_SEARCH của nhánh giả lập: tìm trong cả người offline của danh bạ mẫu, theo đúng quy tắc của server.
  function searchUsersMock(query: string, offset: number, limit: number): Promise<UserSearchResult> {
    const failure = userSearchError(query, limit, offset)
    if (failure) return Promise.resolve({ ok: false, error: describeError({ code: failure.code, message: '' }) })
    const directory = presenceUsers.map((user) => ({ ...user, relation: relationOf(user.username) }))
    return Promise.resolve({ ok: true, ...searchDirectory(currentUser.username, query, directory, offset, limit) })
  }

  function removeFriend(friend: Friend) {
    setFriends((current) => removeBy(current, (item) => item.username, friend.username))
    afterFriendRemoved()
    simulate('FRIEND_REMOVE', { username: friend.username })
    addToast(`Đã hủy kết bạn với ${friend.displayName}.`)
  }

  // ---- nhóm --------------------------------------------------------------

  function addGroup(group: Group, groupMembers: GroupMember[], firstMessage: string) {
    const key = groupKey(group.groupId)
    setGroups((current) => [...current, group])
    setMembers((current) => ({ ...current, [group.groupId]: groupMembers }))
    setConversations((current) => ({
      ...current,
      [key]: {
        key,
        kind: 'group',
        groupId: group.groupId,
        title: group.name,
        peerStatus: 'ok',
        unread: 0,
        messages: [systemMessage(firstMessage)],
      },
    }))
    setActiveInvite(null)
    setActiveKey(key)
    setTab('messages')
  }

  const selfMember: GroupMember = { username: currentUser.username, displayName: currentUser.displayName, online: true }

  function createGroup(name: string): ActionResult | Promise<ActionResult> {
    if (live) return serverGroups.createGroup(name.trim())
    const cleanName = name.trim()
    if (cleanName.length < 1 || cleanName.length > Limits.groupNameMax) return { ok: false, error: 'Tên nhóm không hợp lệ.' }
    nextGroupId.current += 1
    addGroup(
      { groupId: nextGroupId.current, name: cleanName, owner: currentUser.username },
      [selfMember],
      `${currentUser.displayName} đã tạo nhóm`,
    )
    simulate('GROUP_CREATE', { name: cleanName }, { ok: true, data: { group_id: nextGroupId.current } })
    addToast(`Đã tạo nhóm ${cleanName}.`)
    return { ok: true }
  }

  function acceptGroupInvite() {
    if (live) return serverGroups.acceptInvite()
    if (!activeInvite) return
    const invite = activeInvite
    addGroup(
      { groupId: invite.groupId, name: invite.name, owner: invite.fromUsername },
      [{ username: invite.fromUsername, displayName: invite.from, online: true }, selfMember],
      `${currentUser.displayName} đã vào nhóm`,
    )
    setInvites((current) => removeBy(current, (item) => item.groupId, invite.groupId))
    simulate('GROUP_ACCEPT', { group_id: invite.groupId })
    addToast(`Đã tham gia nhóm ${invite.name}.`)
  }

  function declineGroupInvite() {
    if (live) return serverGroups.declineInvite()
    if (!activeInvite) return
    setInvites((current) => removeBy(current, (item) => item.groupId, activeInvite.groupId))
    simulate('GROUP_DECLINE', { group_id: activeInvite.groupId })
    closeConversation()
    addToast('Đã từ chối lời mời nhóm.')
  }

  // Người dùng rời/bị đuổi khỏi nhóm (mock): cập nhật danh sách thành viên và chuyển owner như server (mục 5.5).
  function removeMember(groupId: number, user: User, notice = `${user.displayName} đã rời nhóm`) {
    const before = members[groupId] ?? []
    const group = groups.find((item) => item.groupId === groupId)
    setMembers((current) => ({ ...current, [groupId]: removeBy(current[groupId] ?? [], (item) => item.username, user.username) }))
    if (group) {
      const owner = ownerAfterLeave(group.owner, before.map((item) => item.username), user.username)
      if (owner && owner !== group.owner) setGroups((current) => current.map((item) => (item.groupId === groupId ? { ...item, owner } : item)))
    }
    if (conversations[groupKey(groupId)]) appendMessage(groupKey(groupId), systemMessage(notice))
  }

  // Mock: người được mời (một người bạn) chấp nhận sau ít giây; các thành viên hiện có nhận EVT_GROUP_JOINED.
  function scheduleInviteAcceptance(groupId: number, invitee: GroupMember) {
    window.setTimeout(() => {
      const waiting = pendingInvites.current.get(groupId)
      if (!waiting?.delete(invitee.username)) return
      setMembers((current) => (current[groupId] ? { ...current, [groupId]: addUnique(current[groupId], invitee, (item) => item.username) } : current))
      if (conversations[groupKey(groupId)]) appendMessage(groupKey(groupId), systemMessage(`${invitee.displayName} đã vào nhóm`))
      publishEvent({ type: 'EVT_GROUP_JOINED', data: { group_id: groupId, username: invitee.username } })
    }, INVITE_ACCEPT_MS)
  }

  function inviteToGroup(usernames: string[]): ActionResult | Promise<ActionResult> {
    if (live && activeGroupId) return serverGroups.inviteTo(activeGroupId, usernames)
    if (!activeGroupId) return { ok: false }
    const waiting = pendingInvites.current.get(activeGroupId) ?? new Set<string>()
    pendingInvites.current.set(activeGroupId, waiting)
    const invited: string[] = []
    const failures: string[] = []
    for (const username of usernames) {
      const target = userDirectory.find((item) => item.username === username)
      const failure: Failure | null = groupInviteError({
        callerIsMember: activeGroupMembers.some((member) => member.username === currentUser.username),
        targetExists: target !== undefined,
        targetIsFriend: friends.some((friend) => friend.username === username),
        memberCount: activeGroupMembers.length,
        pendingInvites: waiting.size,
        targetIsMemberOrInvited: activeGroupMembers.some((member) => member.username === username) || waiting.has(username),
      })
      if (failure || !target) {
        simulate('GROUP_INVITE', { group_id: activeGroupId, username }, { ok: false, error: { code: failure?.code ?? ErrorCode.NotFound } })
        failures.push(`${target?.displayName ?? username}: ${describeError({ code: failure?.code ?? ErrorCode.NotFound, message: '' })}`)
        continue
      }
      waiting.add(username)
      simulate('GROUP_INVITE', { group_id: activeGroupId, username })
      invited.push(target.displayName)
      scheduleInviteAcceptance(activeGroupId, { username, displayName: target.displayName, online: target.online })
    }
    if (invited.length > 0) addToast(`Đã gửi lời mời nhóm tới ${invited.join(', ')}.`)
    failures.forEach((text) => addToast(text, 'error'))
    return invited.length > 0 ? { ok: true } : { ok: false, error: failures[0] }
  }

  function kickMember(member: GroupMember) {
    if (activeGroupId === null) return
    if (live) return serverGroups.kick(activeGroupId, member)
    const group = groups.find((item) => item.groupId === activeGroupId)
    const failure = groupKickError(currentUser.username, group?.owner ?? '', member.username, activeGroupMembers.map((item) => item.username))
    if (failure) {
      simulate('GROUP_KICK', { group_id: activeGroupId, username: member.username }, { ok: false, error: { code: failure.code } })
      return addToast(describeError({ code: failure.code, message: '' }), 'error')
    }
    removeMember(activeGroupId, member, `${member.displayName} đã bị xóa khỏi nhóm`)
    simulate('GROUP_KICK', { group_id: activeGroupId, username: member.username })
    addToast(`Đã xóa ${member.displayName} khỏi nhóm.`)
  }

  function leaveGroup() {
    if (activeConversation?.kind !== 'group') return
    const { groupId, title } = activeConversation
    if (live) return serverGroups.leave(groupId, title)
    setGroups((current) => removeBy(current, (group) => group.groupId, groupId))
    leaveToTab('messages')
    simulate('GROUP_LEAVE', { group_id: groupId })
    addToast(`Đã rời nhóm ${title}.`)
  }

  // ---- tin offline (protocol §5.6) ----------------------------------------

  // Mở một cuộc trò chuyện = đã đọc các tin offline của nó: mock gửi OFFLINE_ACK, server (live) thì useServerChat đã ACK ngay khi nhận batch.
  function acknowledgeOffline(count: number) {
    if (!count || live) return
    const remaining = Math.max(0, offlineCount - count)
    setOfflineCount(remaining)
    if (remaining === 0) setOfflineHasMore(false)
  }

  return {
    state: {
      tab,
      search,
      friendFilter,
      activeKey,
      activeConversation,
      infoTarget,
      conversations: conversationList,
      friends,
      pendingIn,
      pendingOut,
      onlineUsers: presenceUsers.filter((user) => user.online), // mọi user đang online, không riêng bạn bè
      userDirectory: presenceUsers,
      relationOf,
      live,
      groups: groupViews,
      invites,
      activeInviteId: activeInvite?.groupId ?? null,
      members: membersView,
      inviteCandidates,
      groupFull: activeGroupMembers.length >= Limits.groupMembersMax,
      kickedGroup,
      toasts,
      offlineCount,
      offlineHasMore,
    },
    actions: {
      setTab: changeTab,
      setSearch,
      setFriendFilter,
      openConversation,
      openFriend,
      openFriendInfo,
      openGroup,
      openGroupInvite,
      acceptGroupInvite,
      declineGroupInvite,
      sendMessage,
      closeConversation,
      openInfo,
      closeInfo: () => setInfoTarget(null),
      acceptFriend: (user: Friend) => {
        if (live) server.acceptFriend(user)
        else acceptFriend(user)
        // Chấp nhận lời mời cuối cùng thì về danh sách bạn để thấy người vừa kết bạn.
        if (pendingIn.length <= 1) setFriendFilter('all')
      },
      rejectFriend: live ? server.rejectFriend : rejectFriend,
      setUserPresence,
      sendFriendRequest: live ? server.sendFriendRequest : sendFriendRequest,
      searchUsers: live ? server.searchUsers : searchUsersMock,
      removeFriend: live ? server.removeFriend : removeFriend,
      createGroup,
      inviteToGroup,
      kickMember,
      leaveGroup,
      acknowledgeOffline,
      clearKickedNotice: () => setKickedGroup(null),
      dismissToast,
    },
  }
}

export type ChatApi = ReturnType<typeof useChatPrototype>
