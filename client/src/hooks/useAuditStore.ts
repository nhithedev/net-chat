import { useEffect, useState } from 'react'

const MAX_LINES = 500

export interface AuditLine {
  id: number
  text: string // "<thời gian> conn=<n> TX|RX seq=... " đúng như dòng trong file audit-<profile>.log
  alert: boolean // dòng bất thường, kết thúc bằng "!!" (GAP, DUP, DROP, CLOSE còn khung chưa gửi...)
}

// Dòng log khung của lõi mạng C (protocol-v2.md mục 9) cho thẻ "Mạng". Mount ở App để không bỏ lỡ
// các dòng của lần kết nối đầu tiên (trước khi người dùng mở panel). Ngoài Electron không có dòng nào.
export default function useAuditStore() {
  const [lines, setLines] = useState<AuditLine[]>([])

  useEffect(() => {
    const api = window.netchat
    if (!api) return
    let nextId = 1
    return api.onAudit((text) => {
      setLines((current) => [...current, { id: nextId++, text, alert: text.endsWith('!!') }].slice(-MAX_LINES))
    })
  }, [])

  return lines
}
