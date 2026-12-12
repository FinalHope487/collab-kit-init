import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

const NOW = Date.parse('2026-12-09T05:00:00Z')
const FIVE = '2026-12-09T08:20:00.093Z'
const NEXT_FIVE = '2026-12-09T13:20:00.000Z'
const WEEK = '2026-12-11T16:00:00.000Z'
const ROWS = [{ role: 'user' as const, text: 'hi', toolUses: [] }]

const five = (percentUsed: number, resetsAt = FIVE) => ({ kind: 'five_hour', percentUsed, resetsAt })
const week = (percentUsed: number) => ({ kind: 'seven_day', percentUsed, resetsAt: WEEK })
const reading = (...rateLimits: ReturnType<typeof five>[]) => ({
  context: { window: 200000 },
  rateLimits,
  changed: ['rateLimits' as const],
})

function world(on: On) {
  const clock = mock.clock(on, { now: NOW })
  const session = mock.session(on)
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('ui.toast', () => ({ value: undefined }))
  on('agent.spawn', () => ({ model: 'm' }))
  const texts = () => session.appended().map(r => JSON.stringify(r.message.content))
  return { clock, texts }
}

const spawn = { tool_use_id: 't1', prompt: 'p', description: 'd', subagentType: 'general-purpose', provider: { plugin: 'engine', tier: 'core' } as any, parentModel: 'm', background: false, fork: false }

test('5 小時四階各送一次，同一階不重複', async ($, on) => {
  const { texts } = world(on)
  await $.session.measure(reading(five(49)))
  expect(texts().length).toBe(0)
  for (const [used, words] of [[50, '用搜尋定位'], [75, '不開新的子代理'], [90, '只讀總結和阻擋項'], [97, '不要 commit']] as const) {
    await $.session.measure(reading(five(used)))
    expect(texts().at(-1)).toContain(words)
    if (used === 75 || used === 90) {
      expect(texts().at(-1)).toContain('docs/testing.md')
      expect(texts().at(-1)).toContain('禁止因 commit 加跑全套')
      expect(texts().at(-1)).toContain('全域影響仍跑全套')
    }
  }
  await $.session.measure(reading(five(98)))
  expect(texts().length).toBe(4)
})

test('一次跨多階只送最嚴的；每週只在 99 送收尾', async ($, on) => {
  const { texts } = world(on)
  await $.session.measure(reading(week(98)))
  expect(texts().length).toBe(0)
  await $.session.measure(reading(week(99)))
  expect(texts().length).toBe(1)
  expect(texts()[0]).toContain('不要 commit')
  await $.session.measure(reading(five(92), week(99)))
  expect(texts().length).toBe(2)
  expect(texts()[1]).toContain('不要 commit')
})

test('重設前 30 分鐘內不送也不擋', async ($, on) => {
  const { clock, texts } = world(on)
  await clock.set(Date.parse('2026-12-09T07:55:00Z'))
  await $.session.measure(reading(five(97)))
  expect(texts().length).toBe(0)
  expect((await $.agent.spawn(spawn)).deny).toBe(undefined)
})

test('75 起擋子代理；使用者指令開的 fork 放行；重設後解除並通知', async ($, on) => {
  const { clock, texts } = world(on)
  await $.session.measure(reading(five(60)))
  expect((await $.agent.spawn(spawn)).deny).toBe(undefined)
  await $.session.measure(reading(five(80)))
  expect((await $.agent.spawn(spawn)).deny).toContain('75% 階')
  expect((await $.agent.spawn({ ...spawn, tool_use_id: '', fork: true })).deny).toBe(undefined)

  await clock.set(Date.parse('2026-12-09T08:30:00Z'))
  expect((await $.agent.spawn(spawn)).deny).toBe(undefined)
  await $.session.measure(reading(five(1, NEXT_FIVE)))
  expect(texts().at(-1)).toContain('恢復預設做法')
})

test('壓縮後補送目前這一階，precompute 不送', async ($, on) => {
  const { texts } = world(on)
  on('session.compact', () => ({ messages: ROWS }))
  on('session.usage', () => ({ value: { startedAt: NOW, context: { window: 200000 }, rateLimits: [five(91)] } }))
  await $.session.measure(reading(five(91)))
  await $.session.compact({ trigger: 'precompute', messages: ROWS })
  expect(texts().length).toBe(1)
  await $.session.compact({ trigger: 'auto', messages: ROWS })
  expect(texts().length).toBe(2)
  expect(texts()[1]).toContain('只讀總結和阻擋項')
})
