import { useEffect, useRef, type Dispatch, type SetStateAction } from 'react'
import type { NetchatResult } from '../lib/netchat'
import type {
  ActivityEvent,
  Conversation,
  Friend,
  LogDetail,
  Toast,
} from '../types/domain'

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

// Người dùng không phải bạn bè không có event online/offline nên phải hỏi lại định kỳ.
const ONLINE_POLL_MS = 5000

function request<T = Record<string, unknown>>(type: string, data?: object): Promise<NetchatResult<T>> {
  const api = window.netchat
  if (!api) return Promise.resolve({ ok: false, error: { code: -1, message: 'Không có lõi mạng' } })
  return api.request<T>(type, data)
}

export default function useServerChat(deps: Deps) {
  const { live, me, setOnlineUsers } = deps
  const names = useRef(new Map<string, string>()) // username -> display_name đã biết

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

  async function refresh() {
    await loadOnline() // trước, để lời mời đang chờ có sẵn tên hiển thị
  }

  // Đăng ký sự kiện một lần; luôn gọi bản mới nhất của hàm để không dùng state cũ.
  const latest = useRef({ refresh, loadOnline })
  useEffect(() => {
    latest.current = {
      refresh,
      loadOnline,
    }
  })

  useEffect(() => {
    const api = window.netchat
    if (!live || !api) return
    void latest.current.refresh()
    const poll = window.setInterval(() => void latest.current.loadOnline(), ONLINE_POLL_MS)
    return () => {
      window.clearInterval(poll)
    }
  }, [live])

  return {
  }
}
