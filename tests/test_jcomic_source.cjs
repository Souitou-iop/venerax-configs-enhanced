const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const context = {
  console,
  URL,
  ComicSource: class {},
  Comic: class {
    constructor(d) {
      Object.assign(this, d);
    }
  },
  ComicDetails: class {
    constructor(d) {
      Object.assign(this, d);
    }
  },
  HtmlDocument: class {},
  Network: {
    get: async () => {
      throw new Error('network stub not set');
    },
    getCookies: async () => [{ name: 'jcomic_access', value: 'verified_user' }],
  },
  Convert: {
    decodeBase64: (s) => new Uint8Array(Buffer.from(s, 'base64')),
    decodeUtf8: (bytes) => Buffer.from(bytes).toString('utf-8'),
  },
};

const source = fs.readFileSync('jcomic.js', 'utf8') + '\nthis.Jcomic = Jcomic;';
vm.runInNewContext(source, context);
const Jcomic = context.Jcomic;

// 1. Lazy pages (4+) use data-fallback over broken img.jcomic.net data-src
assert.strictEqual(
  Jcomic.extractImageUrl({
    attributes: {
      'data-src': 'https://img.jcomic.net/abc/1/004.jpg',
      'data-fallback': 'https://images.jcomic.net/abc/1/004.jpg?X-Amz-Expires=60&amp;X-Amz-Signature=deadbeef',
    },
  }),
  'https://images.jcomic.net/abc/1/004.jpg?X-Amz-Expires=60&X-Amz-Signature=deadbeef'
);

// 2. Eager pages (1-3) and list covers use onerror this.src over broken img.jcomic.net src
assert.strictEqual(
  Jcomic.extractImageUrl({
    attributes: {
      src: 'https://img.jcomic.net/abc/1/001.jpg',
      onerror: "this.onerror=null;this.src='https://images.jcomic.net/abc/1/001.jpg?X-Amz-Expires=60&amp;X-Amz-Signature=cafebabe';",
    },
  }),
  'https://images.jcomic.net/abc/1/001.jpg?X-Amz-Expires=60&X-Amz-Signature=cafebabe'
);

// 3. Direct src/data-src still works when no fallback/onerror exists
assert.strictEqual(
  Jcomic.extractImageUrl({
    attributes: {
      src: 'https://images.jcomic.net/abc/1/002.jpg?X-Amz-Signature=123',
    },
  }),
  'https://images.jcomic.net/abc/1/002.jpg?X-Amz-Signature=123'
);

// 4. onImageLoad and onThumbnailLoad both attach jcomic_access cookie
// 5. loadEp selector also covers plain images.jcomic.net <img> without jcomic-img class
(async () => {
  const inst = new Jcomic();
  const imgCfg = await inst.comic.onImageLoad('https://images.jcomic.net/a.jpg', 'id', 'id');
  const thumbCfg = await inst.comic.onThumbnailLoad('https://images.jcomic.net/a.jpg');
  assert.strictEqual(imgCfg.headers.Cookie, 'jcomic_access=verified_user');
  assert.strictEqual(thumbCfg.headers.Cookie, 'jcomic_access=verified_user');

  let seenSelector = null;
  context.HtmlDocument = class {
    constructor(html) {
      this.html = html;
    }
    querySelectorAll(selector) {
      seenSelector = selector;
      return [
        {
          attributes: {
            src: 'https://images.jcomic.net/abc/1/009.jpg?X-Amz-Expires=60&amp;X-Amz-Signature=abc',
          },
        },
      ];
    }
    dispose() {}
  };
  context.Network.get = async () => ({
    status: 200,
    body: '<html><body><img src="https://images.jcomic.net/abc/1/009.jpg?X-Amz-Expires=60&amp;X-Amz-Signature=abc"></body></html>',
  });
  const res = await inst.comic.loadEp('id', 'id');
  assert.strictEqual(seenSelector, "img.jcomic-img, img[src*='jcomic']");
  assert.deepStrictEqual(Array.from(res.images), [
    'https://images.jcomic.net/abc/1/009.jpg?X-Amz-Expires=60&X-Amz-Signature=abc',
  ]);
  console.log('test_jcomic_source.cjs passed');
})();
