const BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000'

export async function solve(body) {
  let response
  try {
    response = await fetch(`${BASE}/solve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
  } catch {
    throw { message: 'Cannot reach the backend. Is uvicorn running on port 8000?' }
  }
  const data = await response.json().catch(() => null)
  if (response.ok && data) return data
  const detail = data?.detail
  if (typeof detail === 'string') throw { message: detail }
  if (detail?.route) throw { message: detail.message, route: detail.route }
  if (response.status === 422) {
    throw { message: 'Check the question and give every answer field a name and unit.' }
  }
  throw { message: `Request failed (${response.status}).` }
}

// Wakes a sleeping free-tier backend while the visitor reads the page. Errors are ignored.
export function warmUp() {
  fetch(`${BASE}/health`).catch(() => {})
}
