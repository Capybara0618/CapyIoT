import { test } from 'node:test'
import assert from 'node:assert/strict'
import { AgentEventDecoder } from '../src/agentStream.ts'
import {
  visibleAnswer,
  evidenceLinks,
  objectAliases,
  objectTextParts,
  observationText,
} from '../src/agentPresentation.ts'

test('triage suggestions are distinct from confirmed causes and order links', () => {
  assert.equal(observationText('DIAGNOSIS', 'INSUFFICIENT'), '排查方向 · 证据不足，暂缓定位')
  assert.equal(observationText('DIAGNOSIS', 'CONFIRMED'), null)
  assert.equal(observationText('ORDER_INCIDENT', 'I2'), '关联故障 · I2')
})

test('only unique, standalone evidence UUIDs are abbreviated', () => {
  const first = '1234abcd-1234-1234-1234-123456789abc',
    second = '1234abcd-1234-1234-1234-123456789def'
  const refs = (...ids) => [{ sourceObjects: ids.map((sourceId) => ({ sourceId })) }]
  const aliases = objectAliases(refs(first, first, 'K7'))
  assert.deepEqual([...aliases], [[first, '1234abcd…']])
  assert.equal(objectAliases(refs(first, second)).size, 0)
  assert.equal(objectAliases(refs(first, '1234ABCD')).size, 0)
  const raw = '设备 ' + first + '，' + second + ' https://host/path/' + first + '?id=' + first
  assert.equal(
    objectTextParts(raw, aliases)
      .map((part) => aliases.get(part) ?? part)
      .join(''),
    raw.replace(first, '1234abcd…'),
  )
})

const encoder = new TextEncoder()
const event = (name, seq, data = {}, ending = '\n') =>
  `id: ${seq}${ending}event: ${name}${ending}data: ${JSON.stringify({ runId: 'run-1', seq, ...data })}${ending}${ending}`
test('POST SSE survives every UTF-8 and CRLF chunk boundary and suppresses hidden fields', () => {
  const frames = []
  const decoder = new AgentEventDecoder((value) => frames.push(value))
  const source = encoder.encode(
    ': heartbeat\r\n\r\n' +
      event('run.started', 1, {}, '\r\n') +
      event(
        'step.started',
        2,
        {
          summary: '核查摄像机连接',
          thinking: 'private reasoning',
          arguments: { token: 'private' },
        },
        '\r\n',
      ) +
      event('run.completed', 3, { status: 'SUCCEEDED' }, '\r\n'),
  )
  for (const byte of source) decoder.feed(new Uint8Array([byte]))
  decoder.finish()
  assert.equal(frames.length, 3)
  assert.equal(frames[1].data.summary, '核查摄像机连接')
  assert.equal('thinking' in frames[1].data, false)
  assert.equal('arguments' in frames[1].data, false)
})
test('duplicate events are ignored and unknown reasoning events never enter the view', () => {
  const frames = [],
    decoder = new AgentEventDecoder((value) => frames.push(value))
  decoder.feed(
    encoder.encode(
      event('run.started', 1) +
        event('run.started', 1) +
        event('thinking.delta', 2, { contentDelta: 'hidden' }) +
        event('run.completed', 3),
    ),
  )
  decoder.finish()
  assert.equal(frames.length, 2)
})
test('multiline data is assembled and truncated events fail closed', () => {
  const frames = [],
    decoder = new AgentEventDecoder((value) => frames.push(value))
  decoder.feed(
    encoder.encode('id: 1\nevent: run.started\ndata: {"runId":"run-1",\ndata: "seq":1}\n\n'),
  )
  assert.equal(frames.length, 1)
  decoder.feed(encoder.encode('event: answer.delta\ndata: {'))
  assert.throws(() => decoder.finish(), /中断/)
})
test('cross-run injection and sequence mismatches are rejected', () => {
  const decoder = new AgentEventDecoder(() => {})
  decoder.feed(encoder.encode(event('run.started', 1)))
  assert.throws(
    () => decoder.feed(encoder.encode(event('tool.started', 2, { runId: 'other-run' }))),
    /其他运行/,
  )
  const invalid = new AgentEventDecoder(() => {})
  assert.throws(
    () =>
      invalid.feed(
        encoder.encode('id: 9\nevent: run.started\ndata: {"runId":"run-1","seq":1}\n\n'),
      ),
    /标识/,
  )
})
test('oversized payloads are rejected before unbounded buffering', () => {
  const decoder = new AgentEventDecoder(() => {})
  assert.throws(() => decoder.feed(encoder.encode('x'.repeat(262145))), /上限/)
})
test('events after a terminal event cannot replace the answer', () => {
  const frames = [],
    decoder = new AgentEventDecoder((value) => frames.push(value))
  decoder.feed(
    encoder.encode(
      event('run.started', 1) +
        event('run.failed', 2) +
        event('answer.delta', 3, { contentDelta: 'late' }),
    ),
  )
  decoder.finish()
  assert.equal(frames.length, 2)
})
test('claims with missing evidence cannot be presented as verified facts', () => {
  const answer = {
    facts: [{ statement: '设备正常', evidenceIds: ['invented'] }],
    inferences: [],
    recommendations: [],
    unknowns: [],
  }
  assert.equal(visibleAnswer(answer, []), null)
  assert.ok(visibleAnswer({ ...answer, facts: [], unknowns: ['未查询'] }, []))
})
test('evidence navigation permits fixed business routes and rejects injected identities', () => {
  const reference = {
    toolName: 'get_topology_context',
    sourceObjects: [
      { sourceType: 'DEVICE', sourceId: 'ipc-1' },
      { sourceType: 'DEVICE', sourceId: 'https://attacker.example' },
      { sourceType: '__proto__', sourceId: 'bad' },
    ],
  }
  const links = evidenceLinks(reference)
  assert.deepEqual(
    links.map((link) => link.path),
    ['/topology', '/devices'],
  )
  assert.equal(links[0].query.deviceId, 'ipc-1')
})
