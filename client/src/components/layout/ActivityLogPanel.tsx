import { useEffect, useRef, useState } from 'react'
import { useActivityLog } from '../../hooks/ActivityLogContext'
import useDraggable from '../../hooks/useDraggable'
import { eventLabel, eventTone, formatDetail } from '../../lib/activity'
import { formatClock, formatFullTime } from '../../lib/format'
import { hasServer } from '../../lib/netchat'
import Badge from '../common/Badge'
import Button from '../common/Button'
import './ActivityLogPanel.css'

const STICK_THRESHOLD_PX = 40
const DATE_PREFIX = 'YYYY-MM-DD '.length // dòng log bắt đầu bằng ngày; panel chỉ hiện giờ (tooltip có đủ)

type LogTab = 'activity' | 'network'

// Cửa sổ nổi kéo được, hiện log theo thời gian thực. Hai thẻ:
//  - "Hoạt động": sự kiện nghiệp vụ suy ra từ lưu lượng thật (lib/activityMap.ts, bảng activityEvents.json): chỉ việc của
//    chính client này (gửi → / nhận ←), không có nội dung tin. Nút tải xuống xuất JSON cho tools/audit/activity_check.py;
//  - "Mạng": log khung của lõi mạng C (protocol-v2.md mục 9: TX/RX seq=... , GAP, DUP, DROP, CLOSE),
//    cùng định dạng với server.log để đối chiếu bằng tools/audit/merge.py. Chỉ có trong Electron.
export default function ActivityLogPanel() {
  const { entries, audit, panelOpen, setPanelOpen } = useActivityLog()
  const [tab, setTab] = useState<LogTab>('activity')
  const count = tab === 'activity' ? entries.length : audit.length

  // Xuất log hoạt động để đối chiếu với server.log (tools/audit/activity_check.py).
  function exportEntries() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(entries, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'activity.json'
    link.click()
    URL.revokeObjectURL(url)
  }
  const { ref: panelRef, style: panelStyle, handleProps } = useDraggable<HTMLElement>()
  const listRef = useRef<HTMLDivElement>(null)
  const stickToEnd = useRef(true)

  // Đang xem cuối danh sách thì tự cuộn theo dòng mới; cuộn lên đọc thì giữ nguyên.
  useEffect(() => {
    const list = listRef.current
    if (list && stickToEnd.current) list.scrollTop = list.scrollHeight
  }, [entries, audit, tab, panelOpen])

  if (!panelOpen) return null

  function onScroll() {
    const list = listRef.current
    if (list) stickToEnd.current = list.scrollHeight - list.scrollTop - list.clientHeight < STICK_THRESHOLD_PX
  }

  return (
    <aside className="log-panel" ref={panelRef} style={panelStyle} aria-label="Log hoạt động">
      <header className="log-panel__header row" {...handleProps}>
        <i className="dot" data-online="true" />
        <h2 className="grow">Log hoạt động</h2>
        <Badge label={String(count)} variant="muted" />
        {tab === 'activity' && <Button shape="icon" size="sm" variant="outline" icon="download" ariaLabel="Xuất log hoạt động (JSON)" onClick={exportEntries} />}
        <Button shape="icon" size="sm" variant="outline" icon="close" ariaLabel="Tắt log hoạt động" onClick={() => setPanelOpen(false)} />
      </header>
      <div className="log-panel__tabs" role="tablist" aria-label="Loại log">
        {(['activity', 'network'] as const).map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            className="log-panel__tab"
            aria-selected={tab === name}
            onClick={() => {
              stickToEnd.current = true
              setTab(name)
            }}
          >
            {name === 'activity' ? 'Hoạt động' : 'Mạng'}
          </button>
        ))}
      </div>
      <div className="log-panel__list" role="log" ref={listRef} onScroll={onScroll}>
        {tab === 'network' && audit.length === 0 && (
          <p className="subtle">
            {hasServer() ? 'Chưa có khung nào: log khung xuất hiện khi lõi mạng kết nối tới server.' : 'Thẻ này chỉ có trong ứng dụng Electron (lõi mạng C ghi log khung).'}
          </p>
        )}
        {tab === 'network' &&
          audit.map((line) => (
            <div className="log-net" key={line.id} title={line.text} data-alert={line.alert ? '' : undefined}>
              {line.text.slice(DATE_PREFIX)}
            </div>
          ))}
        {tab === 'activity' && entries.map((entry) => (
          <div className="log-line" key={entry.id} title={formatFullTime(entry.ts)}>
            <span className="log-line__time">{formatClock(entry.ts)}</span>
            <span className="log-line__conn">{entry.connId === undefined ? '' : `#${entry.connId}`}</span>
            <span className="log-line__user truncate">{entry.username ?? '-'}</span>
            <span className="log-line__dir" aria-label={entry.dir === 'received' ? 'nhận' : 'gửi'}>{entry.dir === 'received' ? '←' : entry.dir === 'sent' ? '→' : ''}</span>
            <span className="log-line__event" data-tone={eventTone(entry.event)} title={eventLabel(entry.event)}>{entry.event}</span>
            <span className="log-line__detail truncate">{formatDetail(entry.detail)}</span>
          </div>
        ))}
        {tab === 'activity' && entries.length === 0 && <p className="subtle">Chưa có hoạt động nào của client này.</p>}
      </div>
    </aside>
  )
}
