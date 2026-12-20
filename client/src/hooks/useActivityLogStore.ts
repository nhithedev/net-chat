import { useEffect, useRef, useState } from 'react'
import { fromAudit, fromEvent, fromRequest, fromStatus, type Draft } from '../lib/activityMap.ts'
import { hasServer, observeEvents, observeTraffic } from '../lib/netchat'
import type { ActivityLogEntry } from '../types/domain'
import useAuditStore from './useAuditStore'

const MAX_ENTRIES = 200

// Nguồn log dùng chung cho mọi trang. Thẻ "Hoạt động" KHÔNG có hàm ghi log: nó suy ra từ lưu lượng
// (request/response, EVT_*, STATUS, dòng HELLO của lõi; lib/activityMap.ts theo bảng activityEvents.json),
// nên chỉ chứa việc của chính client này và `connId` đúng `conn_id` của server (khớp server.log).
// Thẻ "Mạng" là log khung thật của lõi (useAuditStore).
export default function useActivityLogStore(actor?: string) {
  const audit = useAuditStore()
  // Trình duyệt (không có lõi mạng): một kết nối giả của chính tab này. Electron: bắt đầu rỗng, dòng HELLO của lõi tạo `connect`.
  const [entries, setEntries] = useState<ActivityLogEntry[]>(() =>
    hasServer() ? [] : [{ id: 1, ts: Date.now(), connId: 1, event: 'connect' }],
  )
  const [panelOpen, setPanelOpen] = useState(false)
  const nextId = useRef(2)
  const connId = useRef<number | undefined>(hasServer() ? undefined : 1) // kết nối hiện tại (từ dòng HELLO)
  const session = useRef<string | undefined>(actor) // user đang đăng nhập ở kết nối này
  const actorRef = useRef(actor)

  useEffect(() => {
    actorRef.current = actor
    if (!actor) session.current = undefined
    else session.current ??= actor
  }, [actor])

  useEffect(() => {
    function append(draft: Draft | null) {
      if (!draft) return
      if (draft.connId !== undefined) connId.current = draft.connId
      if (draft.event === 'login_ok' || draft.event === 'resume') session.current = draft.username ?? session.current
      const username = draft.username ?? session.current ?? actorRef.current
      const entry: ActivityLogEntry = {
        id: nextId.current++,
        ts: Date.now(),
        connId: draft.connId ?? connId.current,
        username,
        event: draft.event,
        dir: draft.dir,
        detail: draft.detail,
      }
      setEntries((current) => [...current, entry].slice(-MAX_ENTRIES))
      if (['logout', 'kicked', 'resume_fail', 'timeout'].includes(draft.event)) session.current = undefined
    }

    const offs = [
      observeTraffic((traffic) => append(fromRequest(traffic))),
      observeEvents((evt) => append(fromEvent(evt.type, evt.data))),
    ]
    const api = window.netchat
    if (api) {
      offs.push(
        api.onAudit((line) => append(fromAudit(line))),
        api.onStatus(({ state, reason }) => append(fromStatus(state, reason, session.current !== undefined))),
      )
    }
    return () => offs.forEach((off) => off())
  }, [])

  return { entries, audit, panelOpen, setPanelOpen, live: hasServer() }
}

export type ActivityLogApi = ReturnType<typeof useActivityLogStore>
