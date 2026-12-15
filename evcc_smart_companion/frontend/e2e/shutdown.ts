export default async function stopMockStack() {
  const token = process.env.EVCCSC_TEST_SHUTDOWN
  if (token) {
    await fetch('http://127.0.0.1:8123/mock/shutdown', {
      method: 'POST',
      headers: { 'X-Mock-Token': token },
      signal: AbortSignal.timeout(3000),
    }).catch(() => undefined)
  }
}
