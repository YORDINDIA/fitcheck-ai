const KEY = 'fitcheck.socialImport.activeJobId'

/** The social import a reload picks up again. */
export function getActiveSocialImport(): string | null {
  return localStorage.getItem(KEY)
}

export function setActiveSocialImport(jobId: string | null): void {
  if (jobId) localStorage.setItem(KEY, jobId)
  else localStorage.removeItem(KEY)
}
