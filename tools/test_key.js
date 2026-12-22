// node tools/test_key.js : the request key the recorder and the preview shim share.
const assert = require('node:assert');
const { demoKey } = require('../demo/demo-key.js');

assert.strictEqual(demoKey('GET', '/api/list?share=Pictures&path=Sky', null),
  demoKey('GET', '/api/list?path=Sky&share=Pictures', null), 'query order does not matter');
assert.strictEqual(demoKey('POST', '/api/search', '{"q":"sunset","a":1}'), 'POST /api/search#{"a":1,"q":"sunset"}');
assert.strictEqual(demoKey('GET', '/t/abc?r=90', null), 'GET /t/abc', 'rotation is dropped');
assert.strictEqual(demoKey('POST', '/api/x', '{"b":{"d":1,"c":2}}'), 'POST /api/x#{"b":{"c":2,"d":1}}', 'nested keys sorted');
assert.strictEqual(demoKey('GET', 'https://127.0.0.1:9/api/me', null), 'GET /api/me', 'origin is dropped');
assert.strictEqual(demoKey('get', '/api/me?_=123', null), 'GET /api/me', 'cache-busting dropped');
console.log('test_key: all passed');
