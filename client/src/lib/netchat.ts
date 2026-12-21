// Giao diện `window.netchat` do preload.cjs phơi ra (protocol-v2.md mục 10.4).
// Chỉ có trong Electron; chạy bằng trình duyệt thường (npm run dev) thì không có
// và giao diện dùng dữ liệu giả (nhánh giả lập phát lại cùng dạng lưu lượng bằng simulate()).

import type { Traffic } from './activityMap.ts'

export type NetchatError = { code: number; message: string }
export type NetchatResult<T = Record<string, unknown>> =
  | { ok: true; data: T }
  | { ok: false; error: NetchatError }

export interface NetchatApi {
  connect(opts?: { host?: string; port?: number }): Promise<{ ok: true } | { ok: false; error: NetchatError }>
  disconnect(): Promise<void>
  request<T = Record<string, unknown>>(type: string, data?: object): Promise<NetchatResult<T>>
  /** Phiên đang mở ở main (null nếu chưa đăng nhập); dùng để vào lại sau F5. */
  getSession(): Promise<{ username: string; display_name: string } | null>
  onEvent(cb: (evt: { type: string; data: unknown }) => void): () => void
  onStatus(cb: (s: { state: 'connecting' | 'open' | 'reconnecting' | 'restored' | 'closed'; reason?: string }) => void): () => void
  /** Từng dòng log khung của lõi ("<thời gian> conn=<n> TX|RX seq=...", protocol-v2.md mục 9) cho thẻ "Mạng". */
  onAudit(cb: (line: string) => void): () => void
}

declare global {
  interface Window {
    netchat?: NetchatApi
  }
}

/** Có đang chạy trong Electron với lõi mạng không? */
export function hasServer(): boolean {
  return typeof window !== 'undefined' && window.netchat !== undefined
}

// ---- bus quan sát lưu lượng ------------------------------------------------
// Mọi request đi qua request() và báo cho người quan sát; log hoạt động (useActivityLogStore) suy ra
// sự kiện từ đây, không có lời gọi "ghi log" nào rải trong các hook.

export type { Traffic }
type Observer = (traffic: Traffic) => void
type EventObserver = (evt: { type: string; data: unknown }) => void

const observers = new Set<Observer>()
const eventObservers = new Set<EventObserver>()

export function observeTraffic(cb: Observer): () => void {
  observers.add(cb)
  return () => void observers.delete(cb)
}

export function observeEvents(cb: EventObserver): () => void {
  eventObservers.add(cb)
  return () => void eventObservers.delete(cb)
}

/**
 * Chuyển một EVT_* cho người quan sát. Chỉ useServerChat gọi (nó là hàm nghe `onEvent` đầu tiên của màn chat):
 * log hoạt động không tự đăng ký `onEvent`, vì main chỉ đệm EVT_* khi chưa có ai nghe (mục 10.4) và
 * một hàm nghe đăng ký sớm ở App sẽ làm mất EVT_OFFLINE_MSGS.
 */
export function publishEvent(evt: { type: string; data: unknown }): void {
  eventObservers.forEach((cb) => cb(evt))
}

/** Nhánh giả lập (không có Electron) báo một request/kết quả như thể đã đi qua server. */
export function simulate(type: string, data?: object, result: Traffic['result'] = { ok: true, data: {} }): void {
  observers.forEach((cb) => cb({ type, data: data as Record<string, unknown> | undefined, result }))
}

/** Gửi một request lên server thật (kết nối phải đang mở). */
export async function request<T = Record<string, unknown>>(type: string, data?: object): Promise<NetchatResult<T>> {
  const api = window.netchat
  if (!api) return { ok: false, error: { code: -1, message: 'Không có lõi mạng' } }
  const result = await api.request<T>(type, data)
  observers.forEach((cb) => cb({ type, data: data as Record<string, unknown> | undefined, result }))
  return result
}

/**
 * Như request() nhưng tự kết nối lại nếu kết nối đã đóng (server đóng kết nối chưa đăng nhập
 * sau 30 giây, hoặc sau khi đăng xuất).
 */
export async function call<T = Record<string, unknown>>(type: string, data?: object): Promise<NetchatResult<T>> {
  const api = window.netchat
  if (!api) return { ok: false, error: { code: -1, message: 'Không có lõi mạng' } }
  const conn = await api.connect()
  if (!conn.ok) return { ok: false, error: conn.error }
  return request<T>(type, data)
}
