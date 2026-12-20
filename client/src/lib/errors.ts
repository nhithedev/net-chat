import { ErrorCode } from '../types/protocol'

// Mã lỗi của server (protocol-v2.md mục 6) -> câu báo cho người dùng. Giao diện dựa vào `code`,
// không dựa vào `message` của server. Lỗi riêng của lõi/main (code âm) đã mang sẵn câu tiếng Việt.
const messages: Record<number, string> = {
  [ErrorCode.BadRequest]: 'Yêu cầu không hợp lệ.',
  [ErrorCode.NotAuthenticated]: 'Phiên đăng nhập không còn hiệu lực.',
  [ErrorCode.Permission]: 'Bạn không có quyền thực hiện thao tác này.',
  [ErrorCode.NotFriends]: 'Hai người chưa (hoặc không còn) là bạn bè.',
  [ErrorCode.NotMember]: 'Bạn không còn là thành viên của nhóm này.',
  [ErrorCode.AlreadyExists]: 'Đã tồn tại: đã là bạn bè, đã là thành viên hoặc đã có lời mời đang chờ.',
  [ErrorCode.NotFound]: 'Không tìm thấy người dùng, nhóm hoặc lời mời.',
  [ErrorCode.TooLarge]: 'Nội dung vượt quá giới hạn kích thước.',
  [ErrorCode.RateLimit]: 'Bạn thao tác quá nhanh, hãy thử lại sau giây lát.',
  [ErrorCode.Protocol]: 'Lỗi giao thức với máy chủ.',
  [ErrorCode.Internal]: 'Máy chủ đang gặp sự cố. Vui lòng thử lại.',
  [ErrorCode.UserNotFound]: 'Tên đăng nhập không tồn tại.',
  [ErrorCode.WrongPassword]: 'Mật khẩu chưa chính xác.',
  [ErrorCode.TokenInvalid]: 'Phiên đăng nhập đã hết hạn.',
}

/** Câu báo lỗi tiếng Việt; `overrides` cho phép nói cụ thể hơn theo ngữ cảnh (ví dụ TooLarge của nhóm). */
export function describeError(error: { code: number; message: string }, overrides: Partial<Record<number, string>> = {}): string {
  return overrides[error.code] ?? messages[error.code] ?? error.message
}
