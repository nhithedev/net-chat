import { useEffect, useRef, type Dispatch, type SetStateAction } from 'react'
import { addUnique, removeBy } from '../lib/list'
import type { NetchatResult } from '../lib/netchat'
import type {
  ActionResult,
  ActivityEvent,
  Conversation,
  DmConversation,
  Friend,
  LogDetail,
  Toast,
  UserMessage,
} from '../types/domain'
import { ErrorCode, type ErrorCodeValue } from '../types/protocol'

// Bạn bè, người online và chat 1-1 với server thật (protocol-v2 mục 5.2-5.4).
// Chỉ hoạt động trong Electron; chạy trên trình duyệt thì useChatPrototype dùng dữ liệu giả.

type Deps = {
  live: boolean
  me: string
  activeKey: string | null
  conversations: Record<string, Conversation>
  setFriends: Dispatch<SetStateAction<Friend[]>>
  setPendingIn: Dispatch<SetStateAction<Friend[]>>
  setPendingOut: Dispatch<SetStateAction<Friend[]>>
  setOnlineUsers: Dispatch<SetStateAction<Friend[]>>
  setConversations: Dispatch<SetStateAction<Record<string, Conversation>>>
  showConversation: (key: string) => void
  hideConversation: (key: string) => void
  closeInfo: () => void
  addToast: (text: string, kind?: Toast['kind']) => void
  track: (event: ActivityEvent, detail?: LogDetail) => void
}

type WireUser = { username: string; display_name: string; online?: boolean }
type WireMessage = { msg_id: number; from: string; text: string; ts: number }
type EventData = Partial<WireMessage> & { username?: string; display_name?: string }

// Người dùng không phải bạn bè không có event online/offline nên phải hỏi lại định kỳ.
const ONLINE_POLL_MS = 5000

const errorText: Partial<Record<number, string>> = {
  [ErrorCode.NotFriends]: 'Hai người không còn là bạn bè.',
  [ErrorCode.NotFound]: 'Không tìm thấy người dùng hoặc lời mời.',
  [ErrorCode.AlreadyExists]: 'Đã là bạn bè hoặc đã có lời mời đang chờ.',
  [ErrorCode.TooLarge]: 'Tin nhắn vượt quá 4000 byte.',
  [ErrorCode.RateLimit]: 'Bạn thao tác quá nhanh.',
}

const dmKey = (username: string) => `dm:${username}`

function request<T = Record<string, unknown>>(type: string, data?: object): Promise<NetchatResult<T>> {
  const api = window.netchat
  if (!api) return Promise.resolve({ ok: false, error: { code: -1, message: 'Không có lõi mạng' } })
  return api.request<T>(type, data)
}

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
  const { live, me, setFriends, setPendingIn, setPendingOut, setOnlineUsers, setConversations, addToast, track } = deps
  const names = useRef(new Map<string, string>()) // username -> display_name đã biết

  const nameOf = (username: string) => names.current.get(username) ?? username

  function fail(error: { code: number; message: string }) {
    addToast(errorText[error.code] ?? error.message, 'error')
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
    setOnlineUsers(
      res.data.users
        .filter((user) => user.username !== me)
        .map((user) => ({ username: user.username, displayName: user.display_name, online: true })),
    )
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

  // Nút "Ngắt kết nối": dừng cuộc trò chuyện, bên kia nhận EVT_CHAT_CLOSED.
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
    if (res.ok) track('msg_send', { to: username })
    else fail(res.error)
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
    track('friend_request', { to })
    addToast(`Đã gửi lời mời kết bạn tới ${nameOf(to)}.`)
    await loadFriends()
    return { ok: true }
  }

  async function respond(user: Friend, accept: boolean) {
    const res = await request(accept ? 'FRIEND_ACCEPT' : 'FRIEND_REJECT', { from: user.username })
    if (res.ok) {
      track(accept ? 'friend_accept' : 'friend_reject', { from: user.username })
      if (accept) addToast(`${user.displayName} đã trở thành bạn bè.`)
    } else fail(res.error)
    await loadFriends()
  }

  function dropFriend(username: string) {
    setFriends((current) => removeBy(current, (item) => item.username, username))
    setConversations((current) => {
      const next = { ...current }
      delete next[dmKey(username)]
      return next
    })
    deps.hideConversation(dmKey(username))
  }

  async function removeFriend(friend: Friend) {
    const res = await request('FRIEND_REMOVE', { username: friend.username })
    if (!res.ok) return fail(res.error)
    dropFriend(friend.username)
    deps.closeInfo()
    track('friend_remove', { username: friend.username })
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

  function handleEvent(type: string, data: EventData) {
    const username = data.username ?? data.from ?? ''
    if (data.display_name) names.current.set(username, data.display_name)

    switch (type) {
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
        patch(dmKey(username), () => ({ peerStatus: 'disconnected' }))
        break
      case 'EVT_CHAT_CLOSED':
        patch(dmKey(username), (conversation) => ({
          messages: [
            ...conversation.messages,
            { system: true, msgId: `system-${Date.now()}`, text: `${nameOf(username)} đã dừng cuộc trò chuyện` },
          ],
        }))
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
    const offEvent = api.onEvent((evt) => latest.current.handleEvent(evt.type, (evt.data ?? {}) as EventData))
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
    acceptFriend: (user: Friend) => void respond(user, true),
    rejectFriend: (user: Friend) => void respond(user, false),
    removeFriend: (friend: Friend) => void removeFriend(friend),
  }
}
