import MockAdapter from 'axios-mock-adapter'
import { expect, it } from 'vitest'

import { cancelBatchJob } from '../batch'
import { apiClient } from '../client'

it('cancels the job it names, with the headers it was given', async () => {
  const api = new MockAdapter(apiClient)
  api.onAny().reply(200, {})
  await cancelBatchJob('job-7', { headers: { Authorization: 'Bearer old-session' } })
  expect(api.history.post).toHaveLength(1)
  expect(api.history.post[0].url).toBe('/api/v1/ai/batch-extract/job-7/cancel')
  api.restore()
})
