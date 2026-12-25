const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const context = {
  console,
  setTimeout,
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
  Network: {},
  UI: { showMessage: () => {}, showDialog: () => {} },
  Cookie: class {},
};

const source = fs.readFileSync('ehentai.js', 'utf8') + '\nthis.Ehentai = Ehentai;';
vm.runInNewContext(source, context);
const Ehentai = context.Ehentai;

// toggle_tagmenu 的参数是 `namespace:tag`，翻译词库只认冒号后的标签名。
assert.strictEqual(
  Ehentai.extractTagName("toggle_tagmenu(123,'female:big breasts')"),
  'big breasts',
  'must strip the female namespace prefix'
);
assert.strictEqual(
  Ehentai.extractTagName("toggle_tagmenu(this,'language:chinese')"),
  'chinese',
  'must strip the language namespace prefix'
);
assert.strictEqual(
  Ehentai.extractTagName("toggle_tagmenu(1,'other:foo:bar')"),
  'foo:bar',
  'must only strip the first namespace prefix'
);
assert.strictEqual(
  Ehentai.extractTagName("toggle_tagmenu(1,'big breasts')"),
  'big breasts',
  'must keep a tag without a namespace'
);
assert.strictEqual(
  Ehentai.extractTagName('otherHandler()'),
  'otherHandler()',
  'must fall back to the original onclick when toggle_tagmenu is absent'
);

const html = fs.readFileSync('ehentai.js', 'utf8');
assert.ok(
  html.includes('return Ehentai.extractTagName(onclick);'),
  'detail tag parsing must go through extractTagName'
);

console.log('ehentai source fixture passed');
