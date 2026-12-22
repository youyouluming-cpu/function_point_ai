const assert = require('node:assert/strict')
const check = require('../frontend/public/ufp.js')
for (const [type, files, det, complexity, ufp] of [
  ['ILF', 1, 19, '低', 7], ['ILF', 2, 20, '中', 10], ['ILF', 6, 20, '高', 15],
  ['EIF', 1, 50, '低', 5], ['EIF', 1, 51, '中', 7], ['EIF', 5, 51, '高', 10],
  ['EI', 2, 4, '低', 3], ['EI', 2, 5, '中', 4], ['EI', 2, 16, '高', 6],
  ['EO', 0, 19, '低', 4], ['EO', 3, 6, '中', 5], ['EO', 4, 6, '高', 7],
  ['EQ', 2, 5, '低', 3], ['EQ', 3, 19, '中', 4], ['EQ', 2, 20, '高', 6]
]) {
  const point = {type, ret: files, ftr: files, det, complexity, ufp}
  assert.deepEqual(check(point), {complexity, ufp, message: ''})
  assert.ok(check({...point, ufp: 0}).message)
}
for (const ftr of [0, -1, '', 1.5]) assert.equal(check({type:'EQ', ftr, det: 3}).ufp, undefined)
assert.equal(check({type:'ILF', ret: 1, det: 3, ufp: 2}).ufp, 7)
