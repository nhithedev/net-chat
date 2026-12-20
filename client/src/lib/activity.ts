import type { ActivityEvent, LogDetail } from '../types/domain'
import table from './activityEvents.json'

export type LogTone = 'neutral' | 'info' | 'warning' | 'danger'

type EventRow = { label: string; tone: LogTone }
const rows = table.events as Record<ActivityEvent, EventRow>

// Màu thẻ và nhãn tiếng Việt của sự kiện: đọc từ bảng duy nhất activityEvents.json (một chỗ sửa).
export const eventTone = (event: ActivityEvent): LogTone => rows[event].tone
export const eventLabel = (event: ActivityEvent): string => rows[event].label

export function formatDetail(detail: LogDetail | undefined): string {
  return detail ? Object.entries(detail).map(([key, value]) => `${key}=${value}`).join(' ') : ''
}
