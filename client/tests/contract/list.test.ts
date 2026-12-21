import assert from 'node:assert/strict'
import { test } from 'node:test'
import { matchesQuery } from '../../src/lib/list.ts'

test('tìm kiếm không phân biệt hoa/thường và dấu tiếng Việt', () => {
  assert.equal(matchesQuery('binh', 'Nguyễn Bình'), true)
  assert.equal(matchesQuery('BÌNH', 'nguyen binh'), true)
  assert.equal(matchesQuery('dung', 'Đũng'), true)
  assert.equal(matchesQuery('đ', 'Dũng'), true)
  assert.equal(matchesQuery('nguyen b', 'Nguyễn Bình'), true)
})

test('tìm theo bất kỳ trường nào, bỏ khoảng trắng hai đầu, từ khóa rỗng khớp tất cả', () => {
  assert.equal(matchesQuery('an01', 'Ân', 'an01'), true)
  assert.equal(matchesQuery('  ', 'Ân'), true)
  assert.equal(matchesQuery('', 'Ân'), true)
  assert.equal(matchesQuery(' ân ', 'An'), true)
})

test('không khớp thì loại', () => {
  assert.equal(matchesQuery('xyz', 'Nguyễn Bình', 'binh01'), false)
  assert.equal(matchesQuery('bình', 'Bảo'), false)
})
