import assert from 'node:assert/strict'
import api, { ASK_TIMEOUT_MS, humanizeError } from '../src/api.js'

assert.equal(api.defaults.timeout, 20000)
assert.equal(ASK_TIMEOUT_MS, 90000)
for (const code of ['ETIMEDOUT', 'ECONNABORTED']) {
  assert.match(humanizeError({ code, request: {} }), /超时/)
}
assert.match(humanizeError({ code: 'ERR_NETWORK' }), /网络连接/)
assert.match(humanizeError(new TypeError('internal')), /页面处理/)
assert.match(humanizeError({ response: { status: 504 } }), /超时/)
assert.equal(humanizeError({ response: { status: 502, data: { detail: '模型不可用' } } }), '模型不可用')
console.log('问答超时和错误分类测试通过')
