import type { ChatMessage, Conversation } from '../types/domain'

let counter = 0

// Dòng hệ thống báo bên kia dừng chat / ngắt kết nối. Chỉ ghi vào cuộc trò chuyện đã có tin (chưa có lịch sử
// thì bỏ qua) và bỏ dòng y hệt dòng cuối để khỏi lặp khi cùng một người rớt rồi vào lại liên tục.
export function withNotice(conversation: Conversation, text: string): { messages?: ChatMessage[] } {
  const last = conversation.messages.at(-1)
  if (!last || (last.system && last.text === text)) return {}
  return { messages: [...conversation.messages, { system: true, msgId: `system-${Date.now()}-${++counter}`, text }] }
}
