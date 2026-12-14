const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

const live = process.argv.includes('--live');
const book = { id: '546', title: '薛普先生與波希先生', categories: [{ name: '幽默搞笑' }],
  chapters: [{ legacyId: 7788, title: '公開', access: { kind: 'free' } },
    { legacyId: 7789, title: '付費', access: { kind: 'paid' } }] };
const host = 'https://storage.googleapis.com/creative-comic-collection-reader-private/';
const art = n => ({ id: n, sequence: n, url: host + n + '.jpg' });
const requests = [];
const fixture = async (url, headers, body) => {
  requests.push(url);
  let value;
  if (url.endsWith('/comics')) value = { items: [book] };
  else if (url.endsWith('/546')) value = book;
  else if (url.endsWith('/session')) value = {
    ticket: 'mock-ticket', settings: { batchSize: 2 }, pages: [art(3), art(1), art(2)],
    batch: { validForMs: 600000, images: [art(1), art(2)] },
  };
  else if (url.endsWith('/batch')) {
    assert.deepEqual(JSON.parse(body), { ticket: 'mock-ticket', start: 3 });
    await new Promise(resolve => setTimeout(resolve, 10));
    value = { validForMs: 600000, images: [art(3)] };
  } else throw Error('Unexpected request ' + url);
  return { status: 200, body: JSON.stringify(value) };
};
const curl = (...args) => execFileSync('curl', ['-sS', '--retry', '1', '--max-time', '15', ...args],
  { maxBuffer: 12 * 1024 * 1024, stdio: ['ignore', 'pipe', 'ignore'] });
const getLive = async (url, headers, body) => {
  const args = Object.entries(headers).flatMap(([k,v]) => ['-H', k + ': ' + v]);
  if (body !== undefined) args.push('--data-binary', body);
  const out = curl(...args, '-w', '\n%{http_code}', url).toString();
  return { status: Number(out.slice(-3)), body: out.slice(0, -4) };
};
const net = live ? getLive : fixture;
const context = { Network: { get: net, post: net }, ComicSource: class {},
  ComicDetails: class { constructor(x) { Object.assign(this, x); } } };
vm.runInNewContext(readFileSync('ccc.js', 'utf8') + '\nthis.source = new CCC();', context);
const source = context.source;
(async () => {
  assert.equal(source.version, JSON.parse(readFileSync('index.json')).find(x => x.key === 'ccc').version);
  const search = await source.search.load('薛普先生', null, 1);
  assert.equal(search.comics[0].id, '546');
  const home = await source.explore[0].load(1);
  assert.ok(home.comics.length);
  const category = await source.categoryComics.load('幽默搞笑', null, null, 1);
  assert.ok(category.comics.length);
  const details = await source.comic.loadInfo('546');
  assert.ok(details.chapters['7788']);
  if (live) {
    // This public sample has 17 pages, including images beyond the initial batch.
    const ep = await source.comic.loadEp('546', '8009');
    assert.ok(ep.images.length > 12);
    for (const i of [0, ep.images.length - 1]) {
      const image = await source.comic.onImageLoad(ep.images[i], '546', '8009');
      const jpg = curl('--fail', image.url);
      assert.equal(jpg.subarray(0,3).toString('hex'), 'ffd8ff');
      assert.equal(jpg.subarray(-2).toString('hex'), 'ffd9');
      // Pillow verifies structure and decodes pixels; do not print signed URLs or pages.
      execFileSync('python', ['-c', 'from PIL import Image; import io,sys; im=Image.open(io.BytesIO(sys.stdin.buffer.read())); im.load(); assert im.width>0 and im.height>0'], {input:jpg});
      console.log('JPEG decoded', { page: i+1, bytes: jpg.length });
    }
    console.log('Live CCC source: search, browse, category, detail, free chapter and later image batch passed.');
    return;
  }
  const ep = await source.comic.loadEp('546', '7788');
  assert.equal(ep.images.map(x => x.split('#venera-page-')[1]).join(','), '1,2,3');
  assert.equal((await source.comic.onImageLoad(ep.images[0], '546', '7788')).url, host + '1.jpg');
  const [a,b] = await Promise.all([source.comic.onImageLoad(ep.images[2], '546', '7788'), source.comic.onImageLoad(ep.images[2], '546', '7788')]);
  assert.equal(a.url, host + '3.jpg');
  assert.equal(b.url, a.url);
  assert.equal(requests.filter(x => x.endsWith('/batch')).length, 1);
  await assert.rejects(source.comic.loadEp('546', '7789'), /不是公開免費/);
  assert.equal(requests.filter(x => x.endsWith('/session')).length, 1);
  await assert.rejects(source.comic.loadInfo('../search'), /ID 無效/);
  console.log('CCC unit checks passed');
})().catch(error => { console.error(error.message); process.exitCode = 1; });
