import { useEffect, useRef, type Dispatch, type MutableRefObject, type SetStateAction } from 'react'
import { describeError } from '../lib/errors'
import { addUnique, removeBy } from '../lib/list'
import { request } from '../lib/netchat'
import type {
  ActionResult,
  Conversation,
  Group,
  GroupConversation,
  GroupInvite,
  GroupMember,
  Tab,
  Toast,
  UserMessage,
} from '../types/domain'
import { ErrorCode, Limits } from '../types/protocol'

// Nhóm chat với server thật (protocol-v2 mục 5.5). Chỉ hoạt động trong Electron; ngoài Electron
// useChatPrototype dùng dữ liệu giả. Cùng mẫu với useServerChat: state nằm ở useChatPrototype,
// hook này chỉ biết gọi server và cập nhật state qua các setter được truyền vào.

type Deps = {
  live: boolean
  me: { username: string; displayName: string }
  names: MutableRefObject<Map<string, string>> // username -> display_name, dùng chung với useServerChat
  activeKey: string | null
  activeInvite: GroupInvite | null
  groups: Group[]
  conversations: Record<string, Conversation>
  setGroups: Dispatch<SetStateAction<Group[]>>
  setMembers: Dispatch<SetStateAction<Record<number, GroupMember[]>>>
  setInvites: Dispatch<SetStateAction<GroupInvite[]>>
  setConversations: Dispatch<SetStateAction<Record<string, Conversation>>>
  setKickedGroup: Dispatch<SetStateAction<Group | null>>
  showConversation: (key: string) => void
  clearActive: () => void
  leaveToTab: (tab: Tab) => void
  setTab: (tab: Tab) => void
  addToast: (text: string, kind?: Toast['kind']) => void
}

type WireGroup = { group_id: number; name: string; owner: string }
type WireInvite = { group_id: number; name: string; from: string }
type WireMember = { username: string; display_name: string; online?: boolean }
type WireMessage = { msg_id: number; from: string; text: string; ts: number }
type EventData = { group_id?: number; name?: string; from?: string; username?: string; msg_id?: number; text?: string; ts?: number }

const groupKey = (groupId: number) => `group:${groupId}`
let localCounter = 0
const localId = (prefix: string) => `${prefix}-${Date.now()}-${++localCounter}`

// Lỗi nói cụ thể theo ngữ cảnh của nhóm (mục 5.5, bảng mã lỗi từng lệnh).
const groupErrors: Partial<Record<number, string>> = {
  [ErrorCode.NotMember]: 'Bạn không còn là thành viên của nhóm này.',
  [ErrorCode.Permission]: 'Chỉ chủ nhóm mới được đuổi thành viên.',
  [ErrorCode.NotFriends]: 'Chỉ mời được bạn bè của bạn.',
  [ErrorCode.TooLarge]: `Nhóm đã đủ ${Limits.groupMembersMax} thành viên hoặc nội dung quá dài.`,
  [ErrorCode.AlreadyExists]: 'Người này đã ở trong nhóm hoặc đã được mời.',
  [ErrorCode.NotFound]: 'Không tìm thấy người dùng hoặc lời mời nhóm.',
}

function toGroup(wire: WireGroup): Group {
  return { groupId: wire.group_id, name: wire.name, owner: wire.owner }
}

function toMember(wire: WireMember): GroupMember {
  return { username: wire.username, displayName: wire.display_name, online: Boolean(wire.online) }
}

export default function useServerGroups(deps: Deps) {
  const { live, me, names, setGroups, setMembers, setInvites, setConversations, addToast } = deps
  const nameOf = (username: string) => (username === me.username ? me.displayName : names.current.get(username) ?? username)
  // Server gửi EVT_GROUP_LEFT cho mọi thành viên còn lại, kể cả owner vừa đuổi người đó (group.c: `except` chỉ loại người bị đuổi);
  // owner đã tự ghi "đã bị xóa khỏi nhóm" khi GROUP_KICK ok nên bỏ dòng "đã rời nhóm" tới sau để khỏi hiện hai dòng cho một việc.
  const kickedHere = useRef(new Set<string>())
  const systemMessage = (text: string): Conversation['messages'][number] => ({ system: true, msgId: localId('system'), text })

  function fail(error: { code: number; message: string }) {
    addToast(describeError(error, groupErrors), 'error')
  }

  function patch(key: string, change: (conversation: Conversation) => Partial<Conversation>) {
    setConversations((current) => {
      const conversation = current[key]
      if (!conversation) return current
      return { ...current, [key]: { ...conversation, ...change(conversation) } as Conversation }
    })
  }

  function stub(groupId: number, title: string): GroupConversation {
    return { key: groupKey(groupId), kind: 'group', groupId, title, peerStatus: 'ok', unread: 0, messages: [] }
  }

  function toMessage(wire: WireMessage): UserMessage {
    return { msgId: wire.msg_id, from: wire.from, displayName: nameOf(wire.from), text: wire.text, ts: wire.ts, delivered: true }
  }

  // ---- danh sách ----------------------------------------------------------

  async function loadMembers(groupId: number) {
    const res = await request<{ members: WireMember[] }>('GROUP_MEMBERS', { group_id: groupId })
    if (!res.ok) return false
    res.data.members.forEach((member) => names.current.set(member.username, member.display_name))
    setMembers((current) => ({ ...current, [groupId]: res.data.members.map(toMember) }))
    return true
  }

  // GROUP_LIST gồm cả nhóm đã vào và lời mời đang chờ; số thành viên lấy bằng GROUP_MEMBERS.
  async function loadGroups() {
    const res = await request<{ groups: WireGroup[]; invites: WireInvite[] }>('GROUP_LIST')
    if (!res.ok) return fail(res.error)
    const groups = res.data.groups.map(toGroup)
    setGroups(groups)
    setInvites(res.data.invites.map((invite) => ({ groupId: invite.group_id, name: invite.name, from: nameOf(invite.from), fromUsername: invite.from })))
    setMembers((current) => Object.fromEntries(Object.entries(current).filter(([id]) => groups.some((group) => group.groupId === Number(id)))))
    setConversations((current) => {
      let changed = false
      const next = { ...current }
      for (const group of groups) {
        const conversation = next[groupKey(group.groupId)]
        if (conversation && conversation.title !== group.name) {
          next[conversation.key] = { ...conversation, title: group.name }
          changed = true
        }
      }
      // Nhóm không còn trong danh sách (bị đuổi lúc offline, nhóm bị xóa): bỏ cuộc trò chuyện.
      for (const conversation of Object.values(current)) {
        if (conversation.kind === 'group' && !groups.some((group) => group.groupId === conversation.groupId)) {
          delete next[conversation.key]
          changed = true
        }
      }
      return changed ? next : current
    })
    await Promise.all(groups.map((group) => loadMembers(group.groupId)))
  }

  // ---- hội thoại -----------------------------------------------------------

  async function loadHistory(groupId: number) {
    const key = groupKey(groupId)
    const res = await request<{ history: WireMessage[] }>('GROUP_HISTORY', { group_id: groupId })
    if (!res.ok) {
      patch(key, () => ({ loading: false }))
      fail(res.error)
      if (res.error.code === ErrorCode.NotMember) void loadGroups()
      return
    }
    patch(key, (conversation) => {
      const known = new Set(conversation.messages.map((message) => message.msgId))
      const fresh = res.data.history.filter((message) => !known.has(message.msg_id)).map(toMessage)
      const messages = [...fresh, ...conversation.messages].sort((a, b) => (!a.system && !b.system ? a.ts - b.ts : 0))
      return { messages, loading: false }
    })
  }

  function openGroup(group: Group) {
    const key = groupKey(group.groupId)
    setConversations((current) => {
      const conversation = current[key] ?? stub(group.groupId, group.name)
      return { ...current, [key]: { ...conversation, unread: 0, loading: conversation.messages.length === 0 } }
    })
    deps.showConversation(key)
    void loadHistory(group.groupId)
    void loadMembers(group.groupId)
  }

  function openByKey(key: string) {
    const conversation = deps.conversations[key]
    if (conversation?.kind !== 'group') return false
    const group = deps.groups.find((item) => item.groupId === conversation.groupId)
    openGroup(group ?? { groupId: conversation.groupId, name: conversation.title, owner: '' })
    return true
  }

  // Thêm nhóm vào state và mở luôn cuộc trò chuyện của nó.
  function addGroupLocally(group: Group, members: GroupMember[], firstMessage: string) {
    const key = groupKey(group.groupId)
    setGroups((current) => addUnique(current, group, (item) => item.groupId))
    setMembers((current) => ({ ...current, [group.groupId]: members }))
    setConversations((current) => ({
      ...current,
      [key]: { ...(current[key] ?? stub(group.groupId, group.name)), title: group.name, messages: [...(current[key]?.messages ?? []), systemMessage(firstMessage)] },
    }))
    deps.showConversation(key)
  }

  async function createGroup(name: string): Promise<ActionResult> {
    const res = await request<{ group_id: number }>('GROUP_CREATE', { name })
    if (!res.ok) return { ok: false, error: describeError(res.error, groupErrors) }
    const group: Group = { groupId: res.data.group_id, name, owner: me.username }
    addGroupLocally(group, [{ username: me.username, displayName: me.displayName, online: true }], `${me.displayName} đã tạo nhóm`)
    addToast(`Đã tạo nhóm ${name}.`)
    return { ok: true }
  }

  async function acceptInvite() {
    const invite = deps.activeInvite
    if (!invite) return
    const res = await request<{ members: WireMember[] }>('GROUP_ACCEPT', { group_id: invite.groupId })
    if (!res.ok) {
      fail(res.error)
      if (res.error.code === ErrorCode.NotFound) {
        setInvites((current) => removeBy(current, (item) => item.groupId, invite.groupId)) // lời mời không còn
        deps.clearActive()
      }
      return
    }
    res.data.members.forEach((member) => names.current.set(member.username, member.display_name))
    setInvites((current) => removeBy(current, (item) => item.groupId, invite.groupId))
    addGroupLocally({ groupId: invite.groupId, name: invite.name, owner: invite.fromUsername }, res.data.members.map(toMember), `${me.displayName} đã vào nhóm`)
    deps.setTab('groups')
    addToast(`Đã tham gia nhóm ${invite.name}.`)
    void loadGroups() // người mời chưa chắc là owner: lấy lại owner thật
    void loadHistory(invite.groupId)
  }

  async function declineInvite() {
    const invite = deps.activeInvite
    if (!invite) return
    const res = await request('GROUP_DECLINE', { group_id: invite.groupId })
    if (!res.ok && res.error.code !== ErrorCode.NotFound) return fail(res.error)
    setInvites((current) => removeBy(current, (item) => item.groupId, invite.groupId))
    deps.clearActive()
    addToast('Đã từ chối lời mời nhóm.')
  }

  async function inviteTo(groupId: number, usernames: string[]): Promise<ActionResult> {
    const invited: string[] = []
    const failures: string[] = []
    for (const username of usernames) {
      const res = await request('GROUP_INVITE', { group_id: groupId, username })
      if (res.ok) {
        invited.push(nameOf(username))
      } else {
        failures.push(`${nameOf(username)}: ${describeError(res.error, groupErrors)}`)
      }
    }
    if (invited.length > 0) addToast(`Đã gửi lời mời nhóm tới ${invited.join(', ')}.`)
    failures.forEach((text) => addToast(text, 'error'))
    return invited.length > 0 ? { ok: true } : { ok: false, error: failures[0] }
  }

  async function kick(groupId: number, member: GroupMember) {
    const mark = `${groupId}:${member.username}`
    kickedHere.current.add(mark) // trước khi gửi: EVT_GROUP_LEFT (kênh IPC khác) có thể tới trước kết quả của request
    const res = await request('GROUP_KICK', { group_id: groupId, username: member.username })
    if (!res.ok) {
      kickedHere.current.delete(mark)
      return fail(res.error)
    }
    setMembers((current) => ({ ...current, [groupId]: removeBy(current[groupId] ?? [], (item) => item.username, member.username) }))
    patch(groupKey(groupId), (conversation) => ({ messages: [...conversation.messages, systemMessage(`${member.displayName} đã bị xóa khỏi nhóm`)] }))
    addToast(`Đã xóa ${member.displayName} khỏi nhóm.`)
  }

  function dropGroup(groupId: number) {
    setGroups((current) => removeBy(current, (group) => group.groupId, groupId))
    setMembers((current) => {
      const next = { ...current }
      delete next[groupId]
      return next
    })
    setConversations((current) => {
      const next = { ...current }
      delete next[groupKey(groupId)]
      return next
    })
  }

  async function leave(groupId: number, title: string) {
    const res = await request('GROUP_LEAVE', { group_id: groupId })
    if (!res.ok) return fail(res.error)
    dropGroup(groupId)
    deps.leaveToTab('groups')
    addToast(`Đã rời nhóm ${title}.`)
  }

  async function send(key: string, groupId: number, text: string) {
    const localMessageId = localId('local')
    const message: UserMessage = { msgId: localMessageId, from: me.username, text, ts: Date.now(), delivered: false, sending: true }
    patch(key, (conversation) => ({ messages: [...conversation.messages, message] }))

    const res = await request<{ msg_id: number; ts: number }>('GROUP_MSG_SEND', { group_id: groupId, text })
    // Server không báo "đã giao" cho nhóm: nhận ok là tin đã được lưu và đẩy cho các thành viên online.
    const update: Partial<UserMessage> = res.ok
      ? { msgId: res.data.msg_id, ts: res.data.ts, delivered: true, sending: false }
      : { sending: false, failed: true }
    patch(key, (conversation) => ({
      messages: conversation.messages.map((item) => (!item.system && item.msgId === localMessageId ? { ...item, ...update } : item)),
    }))
    if (!res.ok) {
      fail(res.error)
      if (res.error.code === ErrorCode.NotMember) void loadGroups()
    }
  }

  // ---- event từ server -----------------------------------------------------

  function receiveMessage(wire: WireMessage & { group_id: number }) {
    const key = groupKey(wire.group_id)
    setConversations((current) => {
      const title = deps.groups.find((group) => group.groupId === wire.group_id)?.name ?? `Nhóm ${wire.group_id}`
      const conversation = current[key] ?? stub(wire.group_id, title)
      if (conversation.messages.some((message) => !message.system && message.msgId === wire.msg_id)) return current
      return {
        ...current,
        [key]: {
          ...conversation,
          unread: deps.activeKey === key ? 0 : conversation.unread + 1,
          messages: [...conversation.messages, toMessage(wire)],
        },
      }
    })
  }

  function handleEvent(type: string, data: EventData) {
    const groupId = data.group_id
    if (groupId === undefined) return
    const key = groupKey(groupId)

    switch (type) {
      case 'EVT_GROUP_INVITE': {
        const from = data.from ?? ''
        setInvites((current) => addUnique(current, { groupId, name: data.name ?? `Nhóm ${groupId}`, from: nameOf(from), fromUsername: from }, (item) => item.groupId))
        addToast(`${nameOf(from)} đã mời bạn vào ${data.name ?? 'một nhóm'}.`)
        break
      }
      case 'EVT_GROUP_JOINED': {
        const username = data.username ?? ''
        void loadMembers(groupId).then(() =>
          patch(key, (conversation) => ({ messages: [...conversation.messages, systemMessage(`${nameOf(username)} đã vào nhóm`)] })),
        )
        break
      }
      case 'EVT_GROUP_LEFT': {
        const username = data.username ?? ''
        setMembers((current) => ({ ...current, [groupId]: removeBy(current[groupId] ?? [], (item) => item.username, username) }))
        if (!kickedHere.current.delete(`${groupId}:${username}`)) {
          patch(key, (conversation) => ({ messages: [...conversation.messages, systemMessage(`${nameOf(username)} đã rời nhóm`)] }))
        }
        void loadGroups() // owner rời nhóm thì quyền chuyển cho người khác và không có event
        break
      }
      case 'EVT_GROUP_KICKED': {
        const group = deps.groups.find((item) => item.groupId === groupId)
        if (deps.activeKey === key) deps.leaveToTab('groups')
        dropGroup(groupId)
        deps.setKickedGroup(group ?? { groupId, name: `Nhóm ${groupId}`, owner: '' })
        break
      }
      case 'EVT_GROUP_MSG':
        receiveMessage(data as WireMessage & { group_id: number })
        break
    }
  }

  // Đăng ký sự kiện một lần; luôn gọi bản mới nhất của hàm để không dùng state cũ.
  const latest = useRef({ handleEvent, loadGroups, reopen: () => {} })
  useEffect(() => {
    latest.current = {
      handleEvent,
      loadGroups,
      reopen: () => {
        const conversation = deps.activeKey ? deps.conversations[deps.activeKey] : undefined
        if (conversation?.kind === 'group') void loadHistory(conversation.groupId)
      },
    }
  })

  useEffect(() => {
    const api = window.netchat
    if (!live || !api) return
    const offEvent = api.onEvent((evt) => latest.current.handleEvent(evt.type, (evt.data ?? {}) as EventData))
    const offStatus = api.onStatus(({ state }) => {
      if (state !== 'restored') return
      // Đợi một nhịp để lõi chuyển sang 'open' thì request mới được nhận. Tin gửi lúc rớt mạng
      // tới qua EVT_OFFLINE_MSGS; ở đây chỉ làm mới danh sách và lịch sử nhóm đang mở.
      window.setTimeout(() => void latest.current.loadGroups().then(() => latest.current.reopen()), 100)
    })
    void latest.current.loadGroups()
    return () => {
      offEvent()
      offStatus()
    }
  }, [live])

  return {
    loadGroups,
    openGroup,
    openByKey,
    createGroup,
    acceptInvite: () => void acceptInvite(),
    declineInvite: () => void declineInvite(),
    inviteTo,
    kick: (groupId: number, member: GroupMember) => void kick(groupId, member),
    leave: (groupId: number, title: string) => void leave(groupId, title),
    send,
  }
}
