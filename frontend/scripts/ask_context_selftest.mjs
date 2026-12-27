import assert from 'node:assert/strict'

import { buildHistory } from '../src/askContext.js'

const valid = (question, answer) => ({ question, answer, meta: { step: 'ok' } })
const refused = { question: '讲笑话', answer: '超出范围', meta: { step: '领域拒答' } }
const clarified = { question: '这两种药', answer: '请选择', meta: { step: '澄清' } }

assert.deepEqual(
  buildHistory([valid('第一问', '第一答'), refused, valid('第二问', '第二答')]),
  [{ question: '第二问', answer: '第二答' }],
  '拒答之前的有效轮次不能越过拒答边界进入上下文',
)
assert.deepEqual(buildHistory([valid('第一问', '第一答'), clarified, valid('第二问', '第二答')]),
  [{ question: '第二问', answer: '第二答' }], '澄清轮次也应截断旧上下文')
assert.deepEqual(
  buildHistory([
    { question: '恢复问', answer: '恢复答', meta: { restored: true, evidence: { nodes: [], edges: [] } } },
    { question: '无证据问', answer: '无证据答', meta: { restored: true, evidence: null } },
  ]),
  [], '没有证据的恢复轮次不作为上下文')
assert.equal(
  buildHistory(Array.from({ length: 8 }, (_, i) => valid(`问${i}`, `答${i}`))).length,
  6, '上下文仍限制为最近 6 轮')
console.log('PASS 问答上下文边界 4 项')
