// Advisory only. Course reference: 02_功能点计算与案例, sections 3 and 4.
function checkUfp(point) {
  const {type, ret, ftr, det, complexity, ufp} = point
  const weights = {
    ILF: [7, 10, 15], EIF: [5, 7, 10], EI: [3, 4, 6],
    EO: [4, 5, 7], EQ: [3, 4, 6]
  }
  const data = type === 'ILF' || type === 'EIF'
  const files = data ? ret : ftr
  const minimum = data || type === 'EQ' ? 1 : 0
  if (!Object.hasOwn(weights, type) || !Number.isInteger(det) || det < 1 ||
      !Number.isInteger(files) || files < minimum) {
    return {message: '请核对类型、DET 和' + (data ? ' RET' : ' FTR') + '，当前无法查表。'}
  }
  // The three matrices share the same complexity pattern but use different bins.
  const bin = (n, low, middle) => n <= low ? 0 : n <= middle ? 1 : 2
  const row = data ? bin(files, 1, 5) : bin(files, 1, type === 'EI' ? 2 : 3)
  const col = data ? bin(det, 19, 50) : type === 'EI' ? bin(det, 4, 15) : bin(det, 5, 19)
  const level = [[0, 0, 1], [0, 1, 2], [1, 2, 2]][row][col]
  const expected = weights[type][level]
  const label = ['低', '中', '高'][level]
  return {
    complexity: label, ufp: expected,
    message: label === complexity && ufp === expected ? '' :
      `按当前计数，IFPUG 详细计数表对应${label}复杂度、${expected} UFP。请核对计数和适用规范。`
  }
}

if (typeof module !== 'undefined') module.exports = checkUfp
