import assert from 'node:assert/strict'

import { buildHistory, choiceState, confirmedQuestion } from '../src/askContext.js'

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
const group = { start: 0, end: 3, term: '氯沙坦', options: ['氯沙坦钾片', '氯沙坦钾氢氯噻嗪片'] }
assert.equal(confirmedQuestion('氯沙坦 + 非布司他', [group], ['氯沙坦钾片'], ['非布司他']),
  '氯沙坦钾片 + 非布司他')
assert.equal(confirmedQuestion('氯沙坦 + 非布司他', [group], [], ['非布司他']), '')
assert.equal(confirmedQuestion('氯沙坦 + 非布司他', [group], ['不存在药'], ['非布司他']), '')
const first = { start: 0, end: 3, term: '缬沙坦', options: ['缬沙坦片', '缬沙坦氨氯地平片'] }
const second = { start: 6, end: 9, term: '氯沙坦', options: ['氯沙坦钾片', '氯沙坦钾氢氯噻嗪片'] }
assert.equal(confirmedQuestion('缬沙坦 + 氯沙坦', [first, second],
  ['缬沙坦氨氯地平片', '氯沙坦钾片']), '缬沙坦氨氯地平片 + 氯沙坦钾片')
console.log('PASS 候选分组补全 4 项')

const groupMeta = { messageId: 8, rewritten: '氯沙坦 + 非布司他', entities: ['非布司他'], step: '澄清',
  drug_groups: [group], drug_candidates: [] }
const pending = { question: '氯沙坦 + 非布司他', answer: '请确认', meta: groupMeta }
const confirmed = { question: '氯沙坦钾片 + 非布司他', answer: '结果', meta: { step: 'ok' } }
assert.equal(choiceState([pending], 0), 'groups', '最新未确认问题可选')
const resolved = { ...pending, meta: { ...groupMeta, restored: true, confirmed_names: ['氯沙坦钾片'] } }
assert.equal(choiceState([resolved, pending], 1), 'groups', '确认后仍有新歧义时继续提供新选项')
assert.equal(choiceState([pending, confirmed], 0), 'closed', '被新问题取代的旧选项关闭')
assert.equal(choiceState([confirmed], 0), null, '普通问答不显示选择状态')
assert.equal(choiceState([resolved, confirmed], 0), 'confirmed', '刷新后确认成功的卡片只读')
assert.equal(choiceState([{ question: '旧问', answer: '该药在图谱里对应多个条目', meta: { restored: true } }], 0), 'reload', '旧记录可重新获取候选')
assert.equal(choiceState([{ ...pending, meta: { ...groupMeta, restored: true, messageId: undefined } }, confirmed], 0), 'closed', '旧待确认记录在新问答后失效')
assert.deepEqual(buildHistory([pending, confirmed]), [{ question: confirmed.question, answer: confirmed.answer }], '未确认轮次不进入后续上下文')
const pair = { ...pending, meta: { step: '澄清', drug_candidates: ['甲药', '乙药', '丙药'] } }
assert.equal(choiceState([pair], 0), 'pair')
assert.equal(choiceState([pair, pending], 0), 'closed')
assert.equal(choiceState([resolved], 0), 'confirmed')
assert.deepEqual(buildHistory([resolved, confirmed, pending]), [])
console.log('PASS 药品确认状态与上下文 12 项')
