export function addUnique<T>(list: T[], item: T, key: (value: T) => unknown): T[] {
  return list.some((value) => key(value) === key(item)) ? list : [...list, item]
}

export function removeBy<T>(list: T[], key: (value: T) => unknown, target: unknown): T[] {
  return list.filter((value) => key(value) !== target)
}

// Bỏ dấu và hoa/thường để gõ "binh" vẫn ra "Bình", "dung" ra "Đúng". NFD tách dấu thanh/mũ thành ký tự rời
// (U+0300–U+036F) để xóa; "đ" không tách được nên đổi tay.
function fold(text: string): string {
  return text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/gi, 'd')
    .toLowerCase()
}

export function matchesQuery(query: string, ...fields: string[]): boolean {
  const needle = fold(query.trim())
  return !needle || fields.some((field) => fold(field).includes(needle))
}
