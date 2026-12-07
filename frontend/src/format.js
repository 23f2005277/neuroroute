export const number = (v) => String(Number(v.toPrecision(6)))
export const usd = (v) => `$${v.toFixed(6)}`
export const duration = (ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`)

// A multiple-choice answer arrives as a placeholder number (the schema needs one) with the
// chosen letter as its working. Returns the letter, or null for an ordinary numeric answer.
export const choiceLetter = (a) => {
  if (a.unit !== 'dimensionless') return null
  const m = /^\(?\s*([A-Ea-e])\s*\)?$/.exec(String(a.expression).trim())
  return m ? m[1].toUpperCase() : null
}
