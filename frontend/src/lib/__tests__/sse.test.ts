import { afterEach, describe, expect, it, vi } from 'vitest';

import { createSSEConnection } from '../sse';

const event = (type: string) => `event: ${type}\ndata: {}\n\n`;

/** A stream whose reads the test answers one by one. It ignores the abort. */
function stubStream() {
  const answers: Array<(text: string | null) => void> = [];
  const read = () =>
    new Promise<{ done: boolean; value?: Uint8Array }>((resolve) => {
      answers.push((text) =>
        resolve(text === null ? { done: true } : { done: false, value: new TextEncoder().encode(text) })
      );
    });
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ ok: true, body: { getReader: () => ({ read }) } }))
  );
  return async (text: string | null) => {
    await vi.waitFor(() => expect(answers.length).toBeGreaterThan(0));
    answers.shift()!(text);
    await new Promise((resolve) => setTimeout(resolve));
  };
}

afterEach(() => vi.unstubAllGlobals());

describe('createSSEConnection', () => {
  it('delivers nothing after it is closed, not even data that was already read', async () => {
    const answer = stubStream();
    const seen: string[] = [];
    const onClose = vi.fn();
    const close = createSSEConnection({ url: '/events', onMessage: (m) => seen.push(m.type), onClose });

    await answer(event('image_complete'));
    close();
    await answer(event('job_complete'));

    expect(seen).toEqual(['image_complete']);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('stops inside a chunk when a handler closes the stream', async () => {
    const answer = stubStream();
    const seen: string[] = [];
    const close = createSSEConnection({
      url: '/events',
      onMessage: (m) => {
        seen.push(m.type);
        close();
      },
    });

    await answer(event('job_complete') + event('image_complete'));

    expect(seen).toEqual(['job_complete']);
  });
});
