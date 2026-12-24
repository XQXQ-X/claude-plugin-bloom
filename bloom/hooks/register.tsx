import type { EngineInterface, Register } from 'claude-code'

// Bloom's character as base64, read once.
let character: string | undefined

async function isMac($: EngineInterface): Promise<boolean> {
  try {
    return (await $.session.info()).platform === 'macos'
  } catch {
    return false
  }
}

/** On a Mac, the first time opens a Terminal window that sets Bloom up. */
async function openOnMac($: EngineInterface, app: string): Promise<string> {
  try {
    const { exitCode } = await $.process.run(['/bin/bash', `${app}/mac_setup.sh`, 'open'], { timeoutMs: 25_000 })
    if (exitCode === 3) {
      return 'Bloom needs setting up first. Follow the Terminal window that just opened.'
    }
    return exitCode === 0 ? '' : "Bloom didn't open. Bloom/app/bloom.log in your home folder says why."
  } catch {
    return "Bloom didn't open. Bloom/app/bloom.log in your home folder says why."
  }
}

/** Opens Bloom, or brings it back if it is minimised. Resolves to what went wrong, or "" if nothing did. */
async function openBloom($: EngineInterface): Promise<string> {
  const app = `${$.plugin.root}/app`
  if (await isMac($)) {
    return openOnMac($, app)
  }
  let python = 'pythonw'
  try {
    python = (await $.fs.read(`${app}/python.txt`)).trim() || python
  } catch {
    // packaged without a note of which Python to use: take the one Windows knows
  }
  try {
    const { exitCode } = await $.process.run([python, `${app}/open_bloom.py`], { timeoutMs: 25_000 })
    return exitCode === 0 ? '' : "Bloom didn't open. Bloom\\app\\bloom.log in your user folder says why."
  } catch {
    return "Bloom needs Python, and I couldn't start it."
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'bloom', description: 'Open Bloom, or bring it back if it is minimised' })
    return next(e)
  })

  on('command.run', { command: 'bloom' }, async $ => {
    const problem = await openBloom($)
    return { text: problem || 'Bloom is open.', isTextDisplayOnly: true, exitCode: problem ? 1 : 0 }
  })

  // Claude has no place for plugins in its sidebar. The row above the message box is the nearest there is.
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) {
      return next(e)
    }
    const press = async () => {
      const problem = await openBloom($)
      if (problem) {
        $.ui.toast(problem)
      }
    }
    if (e.surface !== 'desktop') {
      const { Box, Button } = $.ui.resolve(e)
      return (
        <Box>
          <Button key="open" label="Bloom" onPress={press} />
        </Box>
      )
    }
    const png = (character ??= (await $.fs.read(`${$.plugin.root}/icon.png`, { as: 'bytes' })).base64)
    const { Box, Button, Image, Text } = $.ui.resolve(e)
    return (
      <Box>
        <Button key="open" plain label="Open Bloom" onPress={press}>
          <Box gap="sm" alignItems="center">
            <Image source={{ png }} columns={3} rows={1} alt="Bloom" />
            <Text>Bloom</Text>
          </Box>
        </Button>
      </Box>
    )
  })
}
