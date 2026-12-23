import { useEffect, useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import { describeError } from '../lib/errors'
import { withNotice } from '../lib/notice'
import { addUnique, removeBy } from '../lib/list'
import { publishEvent, request } from '../lib/netchat'
import type {
  ActionResult,
  Conversation,
  DmConversation,
  Friend,
  GroupConversation,
  Relation,
  Toast,
  UserMessage,
  UserSearchResult,
} from '../types/domain'
import { ErrorCode, Limits, type ErrorCodeValue } from '../types/protocol'

// Bạn bè, người online, chat 1-1 và tin offline với server thật (protocol-v2 mục 5.2-5.4, 5.6).
// Chỉ hoạt động trong Electron; chạy trên trình duyệt thì useChatPrototype dùng dữ liệu giả.

type Deps = {
  live: boolean
  me: string
  names: MutableRefObject<Map<string, string>> // username -> display_name đã biết, dùng chung với useServerGroups
  activeKey: string | null
  conversations: Record<string, Conversation>
  setFriends: Dispatch<SetStateAction<Friend[]>>
  setPendingIn: Dispatch<SetStateAction<Friend[]>>
  setPendingOut: Dispatch<SetStateAction<Friend[]>>
  setOnlineUsers: Dispatch<SetStateAction<Friend[]>>
  setConversations: Dispatch<SetStateAction<Record<string, Conversation>>>
  setOfflineCount: Dispatch<SetStateAction<number>>
  setOfflineHasMore: Dispatch<SetStateAction<boolean>>
  groupTitle: (groupId: number) => string // tên nhóm đã biết (tin offline của nhóm tới trước GROUP_LIST)
  showConversation: (key: string) => void
  closeInfo: () => void
  addToast: (text: string, kind?: Toast['kind']) => void
}

type WireUser = { username: string; display_name: string; online?: boolean }
type WireSearchUser = WireUser & { online: boolean; relation: Relation }
type WireMessage = { msg_id: number; from: string; text: string; ts: number }
type WireOffline = WireMessage & { kind: 'direct' | 'group'; group_id?: number }
type EventData = Partial<WireMessage> & { username?: string; display_name?: string; messages?: WireOffline[] }

// Người dùng không phải bạn bè không có event online/offline nên phải hỏi lại định kỳ.
const ONLINE_POLL_MS = 5000

const errorText: Partial<Record<number, string>> = {
  [ErrorCode.AlreadyExists]: 'Đã là bạn bè hoặc đã có lời mời đang chờ.',
  [ErrorCode.TooLarge]: 'Tin nhắn vượt quá 4000 byte.',
}

const dmKey = (username: string) => `dm:${username}`

const groupKey = (groupId: number) => `group:${groupId}`

const toMessage = (wire: WireMessage): UserMessage => ({
  msgId: wire.msg_id,
  from: wire.from,
  text: wire.text,
  ts: wire.ts,
  delivered: true,
})

function newConversation(user: { username: string; displayName: string; online: boolean }): DmConversation {
  return {
    key: dmKey(user.username),
    kind: 'dm',
    title: user.displayName,
    username: user.username,
    online: user.online,
    peerStatus: 'ok',
    unread: 0,
    messages: [],
  }
}

export default function useServerChat(deps: Deps) {
  const { live, me, names, setFriends, setPendingIn, setPendingOut, setOnlineUsers, setConversations, addToast } = deps
  const seenOffline = useRef(new Set<number>()) // msg_id đã nhận qua EVT_OFFLINE_MSGS (server giao ít nhất một lần)

  const nameOf = (username: string) => names.current.get(username) ?? username

  function fail(error: { code: number; message: string }) {
    addToast(describeError(error, errorText), 'error')
  }

  function patch(key: string, change: (conversation: Conversation) => Partial<Conversation>) {
    setConversations((current) => {
      const conversation = current[key]
      if (!conversation) return current
      return { ...current, [key]: { ...conversation, ...change(conversation) } as Conversation }
    })
  }

  // ---- danh sách ----------------------------------------------------------

  async function loadOnline() {
    const res = await request<{ users: WireUser[] }>('ONLINE_LIST')
    if (!res.ok) return
    res.data.users.forEach((user) => names.current.set(user.username, user.display_name))
    const users = res.data.users
      .filter((user) => user.username !== me)
      .map((user) => ({ username: user.username, displayName: user.display_name, online: true }))
    setOnlineUsers(users)
    // Người chưa kết bạn không có EVT_USER_ONLINE: thấy họ online lại thì gỡ trạng thái "đã ngắt kết nối"
    // và CHAT_OPEN lại nếu đang mở (server đã xóa trạng thái chat khi họ rớt).
    for (const user of users) {
      const key = dmKey(user.username)
      const conversation = deps.conversations[key]
      if (conversation?.kind !== 'dm' || conversation.peerStatus !== 'disconnected') continue
      patch(key, () => ({ online: true, peerStatus: 'ok' }))
      if (deps.activeKey === key) void loadHistory(user.username)
    }
  }

  // USER_SEARCH (protocol-v2 mục 5.2): tìm trong mọi user đã đăng ký, không riêng người đang online.
  async function searchUsers(query: string, offset: number, limit: number): Promise<UserSearchResult> {
    const res = await request<{ users: WireSearchUser[]; total: number }>('USER_SEARCH', { query, limit, offset })
    if (!res.ok) return { ok: false, error: describeError(res.error, errorText) }
    res.data.users.forEach((user) => names.current.set(user.username, user.display_name))
    return {
      ok: true,
      total: res.data.total,
      users: res.data.users.map((user) => ({
        username: user.username,
        displayName: user.display_name,
        online: user.online,
        relation: user.relation,
      })),
    }
  }

  async function loadFriends() {
    const res = await request<{ friends: WireUser[]; pending_in: string[]; pending_out: string[] }>('FRIEND_LIST')
    if (!res.ok) return fail(res.error)
    res.data.friends.forEach((user) => names.current.set(user.username, user.display_name))
    const pending = (username: string): Friend => ({ username, displayName: nameOf(username), online: false })
    setFriends(
      res.data.friends.map((user) => ({ username: user.username, displayName: user.display_name, online: Boolean(user.online) })),
    )
    setPendingIn(res.data.pending_in.map(pending))
    setPendingOut(res.data.pending_out.map(pending))
  }

  async function refresh() {
    await loadOnline() // trước, để lời mời đang chờ có sẵn tên hiển thị
    await loadFriends()
    // Tin offline có thể tới trước khi biết tên hiển thị: cập nhật tiêu đề các cuộc chat 1-1 đã tạo.
    setConversations((current) => {
      let changed = false
      const next = { ...current }
      for (const conversation of Object.values(current)) {
        if (conversation.kind === 'dm' && nameOf(conversation.username) !== conversation.title) {
          next[conversation.key] = { ...conversation, title: nameOf(conversation.username) }
          changed = true
        }
      }
      return changed ? next : current
    })
  }

  // ---- chat 1-1 -----------------------------------------------------------

  // CHAT_OPEN: báo server đang chat với ai và lấy lịch sử, gộp với tin đang có.
  async function loadHistory(username: string) {
    const key = dmKey(username)
    const res = await request<{ history: WireMessage[] }>('CHAT_OPEN', { with: username })
    if (!res.ok) {
      patch(key, () => ({ loading: false }))
      return fail(res.error)
    }
    patch(key, (conversation) => {
      const known = new Set(conversation.messages.map((message) => message.msgId))
      const fresh = res.data.history.filter((message) => !known.has(message.msg_id)).map((message) => ({ ...toMessage(message), displayName: nameOf(message.from) }))
      const messages = [...fresh, ...conversation.messages].sort((a, b) =>
        !a.system && !b.system ? a.ts - b.ts : 0,
      )
      return { messages, loading: false, peerStatus: 'ok' }
    })
  }

  function openFriend(friend: Friend) {
    const key = dmKey(friend.username)
    setConversations((current) => {
      const conversation = current[key] ?? newConversation(friend)
      return { ...current, [key]: { ...conversation, unread: 0, loading: conversation.messages.length === 0 } }
    })
    deps.showConversation(key)
    void loadHistory(friend.username)
  }

  function openDm(key: string) {
    const conversation = deps.conversations[key]
    if (conversation?.kind !== 'dm') return false
    openFriend({ username: conversation.username, displayName: conversation.title, online: conversation.online })
    return true
  }

  // Nút "Đóng cuộc trò chuyện": dừng cuộc trò chuyện (không ngắt kết nối mạng), bên kia nhận EVT_CHAT_CLOSED.
  function closeChat(key: string) {
    const conversation = deps.conversations[key]
    if (conversation?.kind === 'dm') void request('CHAT_CLOSE', { with: conversation.username })
  }

  async function send(key: string, username: string, text: string) {
    const localId = `local-${Date.now()}-${Math.random().toString(36).slice(2)}`
    const message: UserMessage = { msgId: localId, from: me, text, ts: Date.now(), delivered: false, sending: true }
    patch(key, (conversation) => ({ messages: [...conversation.messages, message] }))

     const res = await request<{ msg_id: number; ts: number; delivered: boolean }>('MSG_SEND', { to: username, text })
    const update: Partial<UserMessage> = res.ok
      ? { msgId: res.data.msg_id, ts: res.data.ts, delivered: res.data.delivered, sending: false }
      : { sending: false, failed: true }
    patch(key, (conversation) => ({
      messages: conversation.messages.map((item) => (!item.system && item.msgId === localId ? { ...item, ...update } : item)),
    }))
    if (!res.ok) fail(res.error)
  }

  // ---- bạn bè -------------------------------------------------------------

  async function sendFriendRequest(input: string): Promise<ActionResult> {
    const to = input.trim().toLowerCase()
    if (to === me) return { ok: false, code: 'self' }
    const res = await request('FRIEND_REQUEST', { to })
    if (!res.ok) {
      // Server trả BadRequest khi username sai định dạng: với người dùng đó là "không tìm thấy".
      const code = res.error.code === ErrorCode.BadRequest ? ErrorCode.NotFound : (res.error.code as ErrorCodeValue)
      return { ok: false, code, error: res.error.message }
    }
    addToast(`Đã gửi lời mời kết bạn tới ${nameOf(to)}.`)
    await loadFriends()
    return { ok: true }
  }

  async function respond(user: Friend, accept: boolean) {
    const res = await request(accept ? 'FRIEND_ACCEPT' : 'FRIEND_REJECT', { from: user.username })
    if (res.ok) {
      if (accept) addToast(`${user.displayName} đã trở thành bạn bè.`)
    } else fail(res.error)
    await loadFriends()
  }

  // Hủy kết bạn chỉ bỏ khỏi danh sách bạn; cuộc chat giữ nguyên (vẫn nhắn được, chỉ hiện badge "Chưa kết bạn").
  function dropFriend(username: string) {
    setFriends((current) => removeBy(current, (item) => item.username, username))
  }

  async function removeFriend(friend: Friend) {
    const res = await request('FRIEND_REMOVE', { username: friend.username })
    if (!res.ok) return fail(res.error)
    dropFriend(friend.username)
    deps.closeInfo()
    addToast(`Đã hủy kết bạn với ${friend.displayName}.`)
  }

  // ---- event từ server ----------------------------------------------------

  function setOnline(username: string, online: boolean) {
    setFriends((current) => current.map((user) => (user.username === username ? { ...user, online } : user)))
    patch(dmKey(username), () => (online ? { online, peerStatus: 'ok' } : { online }))
    void loadOnline()
    // Server đã quên cuộc chat khi người kia rớt: đang mở thì CHAT_OPEN lại.
    if (online && deps.activeKey === dmKey(username)) void loadHistory(username)
  }

  function receiveMessage(wire: WireMessage) {
    const key = dmKey(wire.from)
    setConversations((current) => {
      const conversation = current[key] ?? newConversation({ username: wire.from, displayName: nameOf(wire.from), online: true })
      if (conversation.messages.some((message) => message.msgId === wire.msg_id)) return current
      return {
        ...current,
        [key]: {
          ...conversation,
          peerStatus: 'ok',
          unread: deps.activeKey === key ? 0 : conversation.unread + 1,
          messages: [...conversation.messages, { ...toMessage(wire), displayName: nameOf(wire.from) }],
        },
      }
    })
  }

  // ---- tin offline (protocol-v2 mục 5.6) --------------------------------------

  // EVT_OFFLINE_MSGS tới ngay sau LOGIN/RESUME (kể cả rỗng). Xử lý xong phải OFFLINE_ACK, nếu không
  // server không đánh dấu đã giao và gửi lại ở lần đăng nhập sau; vì vậy khử trùng theo msg_id.
  function receiveOffline(messages: WireOffline[]) {
    if (messages.length === 0) return
    const fresh = messages.filter((message) => !seenOffline.current.has(message.msg_id))
    fresh.forEach((message) => seenOffline.current.add(message.msg_id))

    if (fresh.length > 0) {
      setConversations((current) => {
        const next = { ...current }
        for (const wire of fresh) {
          const isGroup = wire.kind === 'group' && wire.group_id !== undefined
          const key = isGroup ? groupKey(wire.group_id as number) : dmKey(wire.from)
          const conversation: Conversation =
            next[key] ??
            (isGroup
              ? ({ key, kind: 'group', groupId: wire.group_id as number, title: deps.groupTitle(wire.group_id as number), peerStatus: 'ok', unread: 0, messages: [] } satisfies GroupConversation)
              : newConversation({ username: wire.from, displayName: nameOf(wire.from), online: false }))
          if (conversation.messages.some((item) => !item.system && item.msgId === wire.msg_id)) {
            next[key] = conversation
            continue
          }
          next[key] = {
            ...conversation,
            unread: deps.activeKey === key ? conversation.unread : conversation.unread + 1,
            messages: [...conversation.messages, { ...toMessage(wire), displayName: nameOf(wire.from) }],
          }
        }
        return next
      })
      deps.setOfflineCount((current) => current + fresh.length)
    }
    // Đầy một batch thì có thể còn nữa: server đẩy tiếp sau khi nhận ACK.
    deps.setOfflineHasMore(messages.length >= Limits.offlineBatchMax)
    const last = Math.max(...messages.map((message) => message.msg_id))
    void request('OFFLINE_ACK', { up_to_msg_id: last })
  }

  function handleEvent(type: string, data: EventData) {
    const username = data.username ?? data.from ?? ''
    if (data.display_name) names.current.set(username, data.display_name)

    switch (type) {
      case 'EVT_OFFLINE_MSGS':
        receiveOffline(data.messages ?? [])
        break
      case 'EVT_MSG':
        receiveMessage(data as WireMessage)
        break
      case 'EVT_FRIEND_REQUEST':
        setPendingIn((current) => addUnique(current, { username, displayName: nameOf(username), online: true }, (item) => item.username))
        addToast(`${nameOf(username)} đã gửi lời mời kết bạn.`)
        break
      case 'EVT_FRIEND_ACCEPTED':
        addToast(`${nameOf(username)} đã chấp nhận lời mời kết bạn.`)
        void loadFriends()
        break
      case 'EVT_FRIEND_REJECTED':
        setPendingOut((current) => removeBy(current, (item) => item.username, username))
        addToast(`${nameOf(username)} đã từ chối lời mời kết bạn.`)
        break
      case 'EVT_FRIEND_REMOVED':
        dropFriend(username)
        addToast(`${nameOf(username)} đã hủy kết bạn.`)
        break
      case 'EVT_USER_ONLINE':
        setOnline(username, true)
        addToast(`${nameOf(username)} đang online.`)
        break
      case 'EVT_USER_OFFLINE':
        setOnline(username, false)
        break
      case 'EVT_PEER_DISCONNECTED':
        // Cả người chưa kết bạn cũng nhận (không kèm EVT_USER_OFFLINE): hỏi lại để chấm online đổi ngay.
        patch(dmKey(username), (conversation) => ({ peerStatus: 'disconnected', ...withNotice(conversation, `${nameOf(username)} đã ngắt kết nối`) }))
        void loadOnline()
        break
      case 'EVT_CHAT_CLOSED':
        patch(dmKey(username), (conversation) => withNotice(conversation, `${nameOf(username)} đã dừng cuộc trò chuyện`))
        break
    }
  }

  // Đăng ký sự kiện một lần; luôn gọi bản mới nhất của hàm để không dùng state cũ.
  const latest = useRef({ handleEvent, refresh, loadOnline, reopen: () => {} })
  useEffect(() => {
    latest.current = {
      handleEvent,
      refresh,
      loadOnline,
      // Server quên "đang chat với ai" khi rớt kết nối nên phải CHAT_OPEN lại.
      reopen: () => {
        const conversation = deps.activeKey ? deps.conversations[deps.activeKey] : undefined
        if (conversation?.kind === 'dm') void loadHistory(conversation.username)
      },
    }
  })

  useEffect(() => {
    const api = window.netchat
    if (!live || !api) return
    const offEvent = api.onEvent((evt) => {
      publishEvent(evt) // log hoạt động quan sát EVT_* qua đây (xem lib/netchat.ts)
      latest.current.handleEvent(evt.type, (evt.data ?? {}) as EventData)
    })
    const offStatus = api.onStatus(({ state }) => {
      if (state !== 'restored') return
      // Đợi một nhịp để lõi chuyển sang 'open' thì request mới được nhận.
      window.setTimeout(() => void latest.current.refresh().then(() => latest.current.reopen()), 100)
    })
    void latest.current.refresh()
    const poll = window.setInterval(() => void latest.current.loadOnline(), ONLINE_POLL_MS)
    return () => {
      offEvent()
      offStatus()
      window.clearInterval(poll)
    }
  }, [live])

  return {
    openFriend,
    openDm,
    closeChat,
    send,
    sendFriendRequest,
    searchUsers,
    acceptFriend: (user: Friend) => void respond(user, true),
    rejectFriend: (user: Friend) => void respond(user, false),
    removeFriend: (friend: Friend) => void removeFriend(friend),
  }
}
