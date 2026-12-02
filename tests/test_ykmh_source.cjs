const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const calls = [];
const responses = [];

const context = {
  console,
  ComicSource: class {},
  Comic: class {
    constructor(d) {
      Object.assign(this, d);
    }
  },
  Network: {
    get: async (url, headers) => {
      calls.push({ url, headers });
      return responses.shift();
    },
  },
};

const source = fs.readFileSync('ykmh.js', 'utf8') + '\nthis.YKMHSource = YKMHSource;';
vm.runInNewContext(source, context);
const YKMHSource = context.YKMHSource;

(async () => {
  // 1. 403 JS-redirect cookie gate triggers one retry with flat headers
  responses.push(
    { status: 403, body: '<html></html><script> window.location.href ="/manhua/test/"; </script>' },
    { status: 200, body: '<div class="BarTit" id="comicName">测试</div><ul id="chapter-list-1"><li><a href="/manhua/test/1.html"><span>第1话</span></a></li></ul>' }
  );
  const inst = new YKMHSource();
  const info = await inst.comic.loadInfo('https://www.ykmh.net/manhua/test/');
  assert.strictEqual(calls.length, 2);
  assert.strictEqual(calls[0].url, 'https://m.ykmh.net/manhua/test/');
  assert.strictEqual(typeof calls[0].headers['User-Agent'], 'string');
  assert.strictEqual(calls[0].headers.headers, undefined);
  assert.strictEqual(info.chapters.size, 1);

  // 2. Plain 403 without window.location.href does not retry blindly
  calls.length = 0;
  responses.push({ status: 403, body: 'Access Denied' });
  await assert.rejects(() => inst.comic.loadInfo('https://www.ykmh.net/manhua/test/'), /状态码: 403/);
  assert.strictEqual(calls.length, 1);

  // 3. loadEp also passes flat User-Agent header
  calls.length = 0;
  responses.push({ status: 200, body: 'var chapterImages = ["/img/1.jpg"];' });
  const ep = await inst.comic.loadEp('https://www.ykmh.net/manhua/test/', '/manhua/test/1.html');
  assert.strictEqual(calls.length, 1);
  assert.strictEqual(typeof calls[0].headers['User-Agent'], 'string');
  assert.strictEqual(calls[0].headers.headers, undefined);
  assert.deepStrictEqual(Array.from(ep.images), ['https://m.ykmh.net/img/1.jpg']);
  console.log('test_ykmh_source.cjs passed');
})();
