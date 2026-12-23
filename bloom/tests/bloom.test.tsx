import type { SessionInfo } from 'claude-code'
import { expect, test } from 'claude-code/testing'

const BAND = {
  plugin: 'bloom',
  component: 'AbovePrompt',
  requestId: 'band',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 80,
    scroll: { offset: 0, bodyRows: 10 },
    view: {},
  },
} as const

for (const surface of ['desktop', 'terminal'] as const) {
  test(`the button opens Bloom on ${surface}`, async ($, on) => {
    const ran: string[][] = []
    on('session.info', () => ({ value: { platform: 'windows' } as SessionInfo }))
    on('process.run', (_, e) => {
      ran.push([...e.argv])
      return { value: { exitCode: 0, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    })
    on('fs.read', (_, e) =>
      String(e.path).endsWith('icon.png')
        ? { value: { base64: 'iVBORw0KGgo=' } }
        : { value: 'C:/Python/pythonw.exe\n' },
    )

    const ui = await $.ui.mount({ ...BAND, surface })
    await ui.press({ key: 'open' })

    expect(ran.length).toBe(1)
    expect(ran[0]?.[0]).toBe('C:/Python/pythonw.exe')
    expect(ran[0]?.[1]?.endsWith('/app/open_bloom.py')).toBe(true)
    await ui.unmount()
  })
}

test('a failure is told to the person', async ($, on) => {
  const told: string[] = []
  on('session.info', () => ({ value: { platform: 'windows' } as SessionInfo }))
  on('process.run', () => ({
    value: { exitCode: 1, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false },
  }))
  on('fs.read', () => ({ value: 'pythonw' }))
  on('ui.toast', (_, e) => {
    told.push(String(e.text))
    return { value: undefined }
  })

  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'open' })

  expect(told[0]?.startsWith("Bloom didn't open")).toBe(true)
  await ui.unmount()
})

for (const [exitCode, said] of [[0, ''], [3, 'Bloom needs setting up first'], [1, "Bloom didn't open"]] as const) {
  test(`on a Mac it runs the Mac script (exit ${exitCode})`, async ($, on) => {
    const ran: string[][] = []
    const told: string[] = []
    on('session.info', () => ({ value: { platform: 'macos' } as SessionInfo }))
    on('process.run', (_, e) => {
      ran.push([...e.argv])
      return { value: { exitCode, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    })
    on('ui.toast', (_, e) => {
      told.push(String(e.text))
      return { value: undefined }
    })

    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
    await ui.press({ key: 'open' })

    expect(ran.length).toBe(1)
    expect(ran[0]?.[0]).toBe('/bin/bash')
    expect(ran[0]?.[1]?.endsWith('/app/mac_setup.sh')).toBe(true)
    expect(ran[0]?.[2]).toBe('open')
    expect((told[0] ?? '').startsWith(said)).toBe(true)
    expect(told.length).toBe(said ? 1 : 0)
    await ui.unmount()
  })
}
