const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function harness(fetchImpl) {
  const handlers = {};
  const store = new Map();
  const key = request => typeof request === 'string' ? request : request.url;
  const caches = {
    open: async () => ({
      addAll: async () => {},
      put: async (request, response) => store.set(key(request), await response.text())
    }),
    match: async (request, options = {}) => {
      const wanted = key(request);
      if (store.has(wanted)) return new Response(store.get(wanted));
      if (options.ignoreSearch) {
        const base = wanted.split('?')[0];
        for (const [saved, body] of store) if (saved.split('?')[0] === base) return new Response(body);
      }
      return undefined;
    },
    keys: async () => [],
    delete: async () => true
  };
  const self = {
    location: { origin: 'https://goalscope.test', href: 'https://goalscope.test/' },
    clients: { claim: async () => {} },
    skipWaiting: async () => {},
    addEventListener: (name, callback) => { handlers[name] = callback; }
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'sw.js'), 'utf8'), {
    self, caches, fetch: fetchImpl, URL, Response
  });
  return async (url = 'https://goalscope.test/assets/app.js') => {
    const waits = [];
    let responsePromise;
    let waitUntilCalled = false;
    handlers.fetch({
      request: { method: 'GET', mode: 'cors', url },
      respondWith: promise => { responsePromise = promise; },
      waitUntil: promise => { waitUntilCalled = true; waits.push(promise); }
    });
    assert.equal(waitUntilCalled, true, 'cache update must be registered synchronously');
    const response = await responsePromise;
    const result = response.type === 'error' ? { type: 'error' } : { type: response.type, body: await response.text() };
    await Promise.all(waits);
    return result;
  };
}

test('network version replaces cached asset and cached version works offline', async () => {
  let version = 'v1';
  let online = true;
  const get = harness(async () => {
    if (!online) throw new Error('offline');
    return new Response(version);
  });
  assert.deepEqual(await get(), { type: 'default', body: 'v1' });
  version = 'v2';
  assert.deepEqual(await get(), { type: 'default', body: 'v2' });
  online = false;
  assert.deepEqual(await get(), { type: 'default', body: 'v2' });
});

test('failed network request without cache returns a network error response', async () => {
  const get = harness(async () => { throw new Error('offline'); });
  assert.deepEqual(await get(), { type: 'error' });
});
