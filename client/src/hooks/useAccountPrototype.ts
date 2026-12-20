import { useEffect, useState } from 'react'
import { describeError } from '../lib/errors'
import { call, hasServer, simulate } from '../lib/netchat'
import { demoFriends } from '../mocks/chat'
import { ErrorCode, Limits } from '../types/protocol'
import type { Account, ActionResult, Friend, PasswordChangeResult } from '../types/domain'
import useToasts from './useToasts'

type Options = {
  onLogout?: () => void
  onProfileChange?: (account: Account) => void
}

type PasswordForm = { currentPassword: string; newPassword: string; confirmPassword: string }

// Tài khoản: đổi tên (UPDATE_PROFILE), đổi mật khẩu (CHANGE_PASSWORD), danh sách bạn bè (FRIEND_LIST).
// Trong Electron đi qua server thật; trên trình duyệt chạy cùng quy tắc cục bộ và báo lại bằng simulate()
// để log hoạt động dùng đúng một bảng ánh xạ.
export default function useAccountPrototype(initialUser: Account, { onLogout, onProfileChange }: Options = {}) {
  const live = hasServer()
  const [profile, setProfile] = useState<Account>(initialUser)
  const [connections, setConnections] = useState<Friend[]>(live ? [] : demoFriends)
  const { toasts, addToast, dismissToast } = useToasts()

  useEffect(() => {
    if (!live) return
    void call<{ friends: { username: string; display_name: string; online: boolean }[] }>('FRIEND_LIST').then((res) => {
      if (res.ok) {
        setConnections(res.data.friends.map((user) => ({ username: user.username, displayName: user.display_name, online: user.online })))
      }
    })
  }, [live])

  async function saveProfile(name: string): Promise<ActionResult> {
    const displayName = name.trim()
    if (displayName.length < 1 || displayName.length > Limits.displayNameMax) {
      return { ok: false, error: `Tên hiển thị cần từ 1 đến ${Limits.displayNameMax} ký tự.` }
    }
    if (live) {
      const res = await call<{ display_name: string }>('UPDATE_PROFILE', { display_name: displayName })
      if (!res.ok) return { ok: false, error: describeError(res.error) }
      const next = { ...profile, displayName: res.data.display_name }
      setProfile(next)
      onProfileChange?.(next)
    } else {
      const next = { ...profile, displayName }
      simulate('UPDATE_PROFILE', { display_name: displayName })
      setProfile(next)
      onProfileChange?.(next)
    }
    addToast('Đã lưu thay đổi hồ sơ.')
    return { ok: true }
  }

  async function changePassword({ currentPassword, newPassword, confirmPassword }: PasswordForm): Promise<PasswordChangeResult> {
    if (newPassword.length < Limits.passwordMin || newPassword.length > Limits.passwordMax) return { ok: false, code: 'weak_password' }
    if (newPassword !== confirmPassword) return { ok: false, code: 'mismatch' }
    if (live) {
      // Server kiểm tra mật khẩu cũ (mật khẩu không bao giờ được giữ lại ở giao diện).
      const res = await call('CHANGE_PASSWORD', { old_password: currentPassword, new_password: newPassword })
      if (res.ok) {
        addToast('Đã đổi mật khẩu.')
        return { ok: true }
      }
      if (res.error.code === ErrorCode.WrongPassword) return { ok: false, code: 'wrong_password' }
      if (res.error.code === ErrorCode.BadRequest) return { ok: false, code: 'weak_password' }
      return { ok: false, code: 'failed', error: describeError(res.error) }
    }
    if (currentPassword !== profile.password) {
      simulate('CHANGE_PASSWORD', {}, { ok: false, error: { code: ErrorCode.WrongPassword } })
      return { ok: false, code: 'wrong_password' }
    }
    simulate('CHANGE_PASSWORD', {})
    setProfile((current) => ({ ...current, password: newPassword }))
    addToast('Đã đổi mật khẩu.')
    return { ok: true }
  }

  return {
    state: { live, profile, connections, toasts },
    actions: {
      saveProfile,
      changePassword,
      logout: () => onLogout?.(),
      dismissToast,
    },
  }
}
