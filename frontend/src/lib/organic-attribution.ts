const STORAGE_KEY = 'fitcheck-organic-attribution'

const TRACKED_PARAMS = ['utm_source', 'utm_medium', 'utm_campaign'] as const

export type OrganicAttribution = {
  landing_path: string
  referrer_host?: string
  utm_source?: string
  utm_medium?: string
  utm_campaign?: string
}

function readStored(): OrganicAttribution | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as OrganicAttribution) : null
  } catch {
    return null
  }
}

/** Capture first-touch context without storing query strings or personal data. */
export function captureOrganicAttribution(): void {
  const existing = readStored()
  const url = new URL(window.location.href)
  const next: OrganicAttribution = existing || { landing_path: url.pathname }

  for (const key of TRACKED_PARAMS) {
    const value = url.searchParams.get(key)?.trim()
    if (value && !next[key]) next[key] = value.slice(0, 120)
  }

  if (!next.referrer_host && document.referrer) {
    try {
      const referrer = new URL(document.referrer)
      if (referrer.origin !== window.location.origin) next.referrer_host = referrer.hostname
    } catch {
      // Ignore malformed browser referrers.
    }
  }

  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Attribution must never block the app.
  }
}

export function getOrganicAttribution(): OrganicAttribution | undefined {
  return readStored() || undefined
}

export function clearOrganicAttribution(): void {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Ignore storage failures.
  }
}
