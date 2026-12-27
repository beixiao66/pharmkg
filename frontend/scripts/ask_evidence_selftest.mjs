import assert from 'node:assert/strict'
import fs from 'node:fs'
import { summarizeEvidence } from '../src/evidenceSummary.js'

const direct = summarizeEvidence({ evidence: {
  interaction: { level_label: '高风险', source: 'ddinter', match_method: 'direct', interaction_status: 'graded' },
  edges: [{ props: { level: 'Major', source: 'ddinter' } }],
}, faithful: true, evidence_consistent: true })
assert.deepEqual(direct, { level: '高风险', source: 'DDInter', method: '药品节点的直接记录', warning: '' })

const ingredient = summarizeEvidence({ evidence: { interaction: {
  level_label: '中等风险', source: 'ddinter', match_method: 'ingredient', interaction_status: 'graded',
} } })
assert.equal(ingredient.method, '按有效成分匹配，属于成分间记录')
const same = summarizeEvidence({ evidence: { interaction: {
  level_label: '成分重复', match_method: 'ingredient', interaction_status: 'same_ingredient',
} } })
assert.equal(same.method, '两种药品含有相同有效成分')
assert.equal(summarizeEvidence({ evidence: { edges: [{ props: { level: 'Unknown', source: 'insert' } }] } }).level, '严重程度未知')
assert.equal(summarizeEvidence({ evidence: { edges: [{ props: { level: 'Minor', source: 'opencmkg' } }] } }).source, 'OpenCMKG')
assert.match(summarizeEvidence({ faithful: false }).warning, /一致性/)
assert.equal(summarizeEvidence({ faithful: true }).warning, '')

const page = fs.readFileSync(new URL('../src/views/AskView.vue', import.meta.url), 'utf8')
for (const hidden of ['实际执行的 CYPHER', '查询参数', 'rows_preview', 'data-test="cypher"', 'eviFacts.nodes', 'eviFacts.edges', 'faithfulText']) {
  assert.equal(page.includes(hidden), false, `不应向普通用户展示：${hidden}`)
}
assert.match(page, /<EvidenceGraph[^>]*\bfriendly\b/s)
console.log('PASS 用户可见依据摘要与敏感技术字段隐藏检查')
