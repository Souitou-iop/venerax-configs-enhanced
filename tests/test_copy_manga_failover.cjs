const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const calls = [];
const routes = [];
const store = {};
const context = {
  console,
  randomInt: (a, b) => a + Math.floor(Math.random() * (b - a + 1)),
  ComicSource: class {},
  Comic: class { constructor(d) { Object.assign(this, d); } },
  ComicDetails: class { constructor(d) { Object.assign(this, d); } },
  HtmlDocument: class {},
  Convert: {
    encodeUtf8: (s) => Buffer.from(s),
    decodeBase64: (s) => Buffer.from(s, 'base64'),
    hmacString: () => 'sig',
  },
  Network: {
    get: async (url, headers) => {
      calls.push(url);
      for (const r of routes) {
        if (r.match(url)) return r.reply(url);
      }
      throw new Error('unrouted ' + url);
    },
  },
  UI: { showMessage: () => {} },
  APP: { version: '1.5.0' },
};
context.ComicSource.prototype.loadData = function (k) { return store[k]; };
context.ComicSource.prototype.saveData = function (k, v) { store[k] = v; };
context.ComicSource.prototype.deleteData = function (k) { delete store[k]; };
context.ComicSource.prototype.loadSetting = function (k) { return { base_url: 'api.copy2000.online', region: '0', image_quality: '1500' }[k]; };
context.ComicSource.prototype.isAppVersionAfter = () => true;

const source = fs.readFileSync('copy_manga.js', 'utf8') + '\nthis.CopyManga = CopyManga;';
vm.runInNewContext(source, context);
const CopyManga = context.CopyManga;

const detail = {
  code: 200, results: {
    comic: { name: 'T', cover: 'c', author: [{ name: 'a', path_word: 'a' }], theme: [{ name: 'tag' }],
      datetime_updated: '2026-01-01', brief: 'b', status: { display: '连载' }, uuid: 'uuid-1' },
    groups: { default: { name: '默认', path_word: 'default', count: 2 } },
  },
};
const chapters = { code: 200, results: { total: 2, list: [{ uuid: 'u1', name: '1' }, { uuid: 'u2', name: '2' }] } };
const query = { code: 200, results: { collect: null } };

(async () => {
  const inst = new CopyManga();
  inst.init();

  // 1. primary mirror 210 on detail -> fallback to api.mangacopy.com
  routes.length = 0;
  routes.push(
    { match: (u) => u.includes('api.copy2000.online/api/v3/comic2/t1?'), reply: () => ({ status: 200, body: JSON.stringify({ code: 210, message: '破解版本限制' }) }) },
    { match: (u) => u.includes('api.copy-manga.com/api/v3/comic2/t1?'), reply: () => ({ status: 210, body: JSON.stringify({ code: 210, message: '210 风控' }) }) },
    { match: (u) => u.includes('api.mangacopy.com/api/v3/comic2/t1?'), reply: () => ({ status: 200, body: JSON.stringify(detail) }) },
    { match: (u) => u.includes('/query'), reply: () => ({ status: 200, body: JSON.stringify(query) }) },
    { match: (u) => u.includes('/chapters'), reply: () => ({ status: 200, body: JSON.stringify(chapters) }) },
  );
  let info = await inst.comic.loadInfo('t1');
  assert.strictEqual(info.title, 'T');
  assert.strictEqual(info.chapters.get('默认').size, 2, JSON.stringify(Array.from(info.chapters.keys())));
  assert.strictEqual(store._lastGoodEndpoint, 'https://api.mangacopy.com');
  assert.ok(calls.some(u => u.includes('api.copy2000.online')));
  assert.ok(calls.some(u => u.includes('api.mangacopy.com')));
  console.log('1 ok: detail 210 failover');

  // 2. detail ok on primary but chapters 210 -> chapter failover
  calls.length = 0;
  routes.length = 0;
  routes.push(
    { match: (u) => u.includes('/api/v3/comic2/t2?'), reply: () => ({ status: 200, body: JSON.stringify(detail) }) },
    { match: (u) => u.includes('/query'), reply: () => ({ status: 200, body: JSON.stringify(query) }) },
    { match: (u) => u.includes('api.copy2000.online') && u.includes('/chapters'), reply: () => ({ status: 200, body: JSON.stringify({ code: 210, message: 'chapters 210' }) }) },
    { match: (u) => u.includes('/chapters'), reply: () => ({ status: 200, body: JSON.stringify(chapters) }) },
  );
  info = await inst.comic.loadInfo('t2');
  assert.strictEqual(info.chapters.get('默认').size, 2, JSON.stringify(Array.from(info.chapters.keys())));
  console.log('2 ok: chapters 210 failover');

  // 3. all mirrors 210 -> surfaces message
  routes.length = 0;
  routes.push(
    { match: (u) => u.includes('/api/v3/comic2/t3?'), reply: () => ({ status: 200, body: JSON.stringify({ code: 210, message: '請到官網更新最新APP' }) }) },
  );
  await assert.rejects(() => inst.comic.loadInfo('t3'), /請到官網更新最新APP/);
  console.log('3 ok: all mirrors 210 message');

  // 4. favorite query failure must not fail loadInfo
  routes.length = 0;
  routes.push(
    { match: (u) => u.includes('/api/v3/comic2/t4?'), reply: () => ({ status: 200, body: JSON.stringify(detail) }) },
    { match: (u) => u.includes('/query'), reply: () => ({ status: 500, body: 'boom' }) },
    { match: (u) => u.includes('/chapters'), reply: () => ({ status: 200, body: JSON.stringify(chapters) }) },
  );
  info = await inst.comic.loadInfo('t4');
  assert.strictEqual(info.isFavorite, false);
  console.log('4 ok: favorite query failure tolerated');

  store._lastGoodEndpoint = null;

  // 5. loadEp: primary 210 (in body, HTTP 200) -> next mirror succeeds
  routes.length = 0;
  routes.push(
    { match: (u) => u.includes('api.copy2000.online/api/v3/comic/c1/chapter2/e1'), reply: () => ({ status: 200, body: JSON.stringify({ code: 210, message: '請到官網更新最新APP' }) }) },
    { match: (u) => u.includes('/chapter2/e1'), reply: () => ({ status: 200, body: JSON.stringify({ code: 200, results: { chapter: { contents: [{ url: 'https://img/c1x.jpg' }], words: [0] } } }) }) },
  );
  const ep = await inst.comic.loadEp('c1', 'e1');
  assert.deepStrictEqual(Array.from(ep.images), ['https://img/c1500x.webp']);
  assert.ok(calls.some(u => u.includes('api.copy2000.online') && u.includes('/chapter2/e1')));
  assert.ok(calls.some(u => !u.includes('api.copy2000.online') && u.includes('/chapter2/e1')));
  console.log('5 ok: loadEp mirror failover');

  // 6. loadEp: all mirrors 210 -> error message
  routes.length = 0;
  routes.push({ match: (u) => u.includes('/chapter2/e2'), reply: () => ({ status: 200, body: JSON.stringify({ code: 210, message: '請到官網更新最新APP' }) }) });
  await assert.rejects(() => inst.comic.loadEp('c1', 'e2'), /請到官網更新最新APP/);
  console.log('6 ok: loadEp all mirrors blocked');
})();
