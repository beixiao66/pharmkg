import assert from 'node:assert/strict'
import { ingredientPath } from '../src/ingredientPath.js'

const nodes = [
  { id: 'left', label: '硫酸氢氯吡格雷片', type: 'Drug' },
  { id: 'right', label: '奥美拉唑肠溶胶囊', type: 'Drug' },
  { id: 'DDInter1340', label: '奥美拉唑', type: 'Ingredient' },
  { id: '氯吡格雷（DDInter413）', label: '氯吡格雷（DDInter413）', type: 'Ingredient' },
]
const edges = [
  { source: 'right', target: nodes[2].id, directed: true },
  { source: nodes[2].id, target: nodes[3].id, directed: false, label: '成分相互作用' },
  { source: 'left', target: nodes[3].id, directed: true },
]
const path = ingredientPath({ nodes, edges })
assert.deepEqual(path.branches.map(({ drug, ingredient, code }) => [drug, ingredient, code]), [
  ['硫酸氢氯吡格雷片', '氯吡格雷', 'DDInter413'],
  ['奥美拉唑肠溶胶囊', '奥美拉唑', 'DDInter1340'],
])
assert.equal(path.relation, '成分相互作用')
assert.equal(ingredientPath({ nodes, edges: edges.slice(1) }), null)
assert.equal(ingredientPath({ nodes, edges: edges.map((edge) => ({ ...edge, directed: true })) }), null)
assert.equal(ingredientPath({ nodes: nodes.slice(0, 2), edges: [] }), null)
console.log('PASS 成分路径、编号、原药名和普通图回退')
