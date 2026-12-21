import { useState } from 'react'
import { call, hasServer } from '../lib/netchat'
import { Limits } from '../types/protocol'
import type { Account, ActionResult, PasswordChangeResult } from '../types/domain'
import useToasts from './useToasts'

type Options = {
  onLogout?: () => void
  onProfileChange?: (account: Account) => void
}

type ProfileUpdates = { displayName: string }
type PasswordForm = { currentPassword: string; newPassword: string; confirmPassword: string }

// F-ACC-3/F-ACC-4: trong Electron gửi CHANGE_PASSWORD / UPDATE_PROFILE lên server
// (protocol-v2 5.1); ngoài Electron chỉ đổi trên máy để thử giao diện.
export default function useAccountPrototype(initialUser: Account, { onLogout, onProfileChange }: Options = {}) {
  const [profile, setProfile] = useState<Account>(initialUser)
  const { toasts, addToast, dismissToast } = useToasts()

  async function saveProfile(updates: ProfileUpdates): Promise<ActionResult> {
    const displayName = updates.displayName.trim()
    if (displayName.length < 1 || displayName.length > Limits.displayNameMax) {
      return { ok: false, error: `Tên hiển thị cần từ 1 đến ${Limits.displayNameMax} ký tự.` }
    }
    let saved = displayName
    if (hasServer()) {
      const res = await call<{ display_name: string }>('UPDATE_PROFILE', { display_name: displayName })
      if (!res.ok) return { ok: false, error: res.error.message || 'Không thể lưu hồ sơ.' }
      saved = res.data.display_name
    }
    const next = { ...profile, displayName: saved }
    setProfile(next)
    onProfileChange?.(next)
    addToast('Đã lưu thay đổi hồ sơ.')
    return { ok: true }
  }

  async function changePassword({ currentPassword, newPassword, confirmPassword }: PasswordForm): Promise<PasswordChangeResult> {
    if (newPassword.length < Limits.passwordMin) return { ok: false, code: 'weak_password' }
    if (newPassword !== confirmPassword) return { ok: false, code: 'mismatch' }
    if (hasServer()) {
      const res = await call('CHANGE_PASSWORD', { old_password: currentPassword, new_password: newPassword })
      if (!res.ok) return { ok: false, code: res.error.code === 1002 ? 'wrong_password' : 'failed' }
    } else {
      if (currentPassword !== profile.password) return { ok: false, code: 'wrong_password' }
      setProfile((current) => ({ ...current, password: newPassword }))
    }
    addToast('Đã đổi mật khẩu.')
    return { ok: true }
  }

  return {
    state: { profile, toasts },
    actions: {
      saveProfile,
      changePassword,
      logout: () => onLogout?.(),
      dismissToast,
    },
  }
}
