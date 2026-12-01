export const number = (v) => String(Number(v.toPrecision(6)))
export const usd = (v) => `$${v.toFixed(6)}`
export const duration = (ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`)
