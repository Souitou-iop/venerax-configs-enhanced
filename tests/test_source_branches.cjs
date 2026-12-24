const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

function load(file, className, Network) {
  const Source = vm.runInNewContext(readFileSync(file, "utf8") + "\n" + className, {
    Network,
    ComicSource: class {
      loadData(key) { return key === "token" ? "fixture" : null; }
      loadSetting() { return "example.invalid"; }
    },
    ComicDetails: class { constructor(fields) { Object.assign(this, fields); } },
    HtmlDocument: class {
      querySelector() { return null; }
      querySelectorAll() { return []; }
    },
  });
  return new Source();
}

test("mhkan falls back to raw links and deduplicates chapters without DOM anchors", async () => {
  const source = load("mhkan.js", "Mhkan", {
    get: async () => ({ status: 200, body: "/comic/12/4.html /comic/12/4.html /comic/12/9.html" }),
  });
  const info = await source.comic.loadInfo("12");
  assert.deepEqual([...info.chapters.keys()], ["4", "9"]);
});

test("ykmh builds both category sort directions", async () => {
  const urls = [];
  const source = load("ykmh.js", "YKMHSource", {});
  source.constructor.fetchPage = async url => {
    urls.push(url);
    return { status: 200, body: "" };
  };
  await source.categoryComics.load("", "", ["update", "0"], 1);
  await source.categoryComics.load("", "abc", ["post-发布时间", "1-升序"], 2);
  assert.deepEqual(urls, [
    "https://www.ykmh.net/list/update/?page=1",
    "https://www.ykmh.net/list/abc/-post/2/",
  ]);
});

test("hot_manga reports the detail HTTP status when favorites succeed", async () => {
  const source = load("hot_manga.js", "HotManga", {
    get: async url => url.endsWith("/query")
      ? { status: 200, body: '{"results":{"collect":null}}' }
      : { status: 503 },
  });
  await assert.rejects(source.comic.loadInfo("12"), reason => reason === "Invalid status code: 503");
});

test("copy_manga reports expired login when posting a comment returns 401", async () => {
  const source = load("copy_manga.js", "CopyManga", { post: async () => ({ status: 401 }) });
  Object.defineProperty(source, "headers", { value: {} });
  await assert.rejects(source.comic.sendComment("12", "34", "test"), reason => reason === "Login expired");
});

test("sisimanhua does not request a duplicate homepage as page 2", async () => {
  const urls = [];
  const source = load("sisimanhua.js", "Sisimanhua", {
    get: async url => { urls.push(url); return { status: 200, body: "" }; },
  });
  source.constructor.parseList = () => [{ id: "demo" }];
  const explore = source.explore[0];
  assert.equal((await explore.load(1)).maxPage, 1);
  assert.equal((await explore.load(2)).comics.length, 0);
  assert.equal(urls.length, 1);
  await source.search.load("demo", [], 2);
  assert.match(urls[1], /GetWapList.*page=2/);
});

test("MangaDex does not expose a rating operation which never submits", () => {
  const source = load("manga_dex.js", "MangaDex", {});
  assert.equal(source.comic.starRating, undefined);
});

test("copy_manga homepage fails over after a reset and an empty response", async () => {
  const calls = [];
  const source = load("copy_manga.js", "CopyManga", {
    get: async url => {
      calls.push(url);
      if (calls.length === 1) throw new Error("connection reset");
      const comics = calls.length === 2 ? [] : [{ path_word: "demo", name: "Demo" }];
      return { status: 200, body: JSON.stringify({ code: 200, results: { hotComics: comics } }) };
    },
  });
  Object.defineProperty(source, "headers", { value: {} });
  let lastGood;
  source.loadData = () => lastGood;
  source.saveData = (key, value) => { lastGood = value; };
  const groups = await source.explore[0].load();
  assert.equal(groups["热门"][0].id, "demo");
  assert.equal(new Set(calls).size, 3);
  await source.explore[0].load();
  assert.equal(calls[3], calls[2]);
});

test("copy_manga homepage does not retry a login or rate-limit response", async () => {
  for (const status of [401, 429, 210]) {
    let calls = 0;
    const source = load("copy_manga.js", "CopyManga", {
      get: async () => { calls++; return { status }; },
    });
    Object.defineProperty(source, "headers", { value: {} });
    await assert.rejects(source.explore[0].load(), new RegExp(String(status)));
    assert.equal(calls, 1);
  }
});

test("ikmmh reads the new inline chapter list without contacting the legacy API", async () => {
  const url = "https://www.ikmmh.com/book/12/";
  const calls = [];
  const code = readFileSync("ikmmh.js", "utf8") + "\nnew Ikm()";
  const source = vm.runInNewContext(code, {
    ComicSource: class {},
    Network: { get: async address => { calls.push(address); return { status: 200, body: "" }; } },
    HtmlDocument: class {
      querySelector(selector) {
        return selector.includes("og:title") ? { attributes: { content: "Demo" } } : null;
      }
      querySelectorAll(selector) {
        assert.equal(selector, "a.comic-chapter-link");
        return [12, 34].map(id => ({ attributes: { href: "/chapter/" + id + "/1.html", title: "First" } }));
      }
    },
  });
  source.favorites.loadComics = async () => ({ comics: [] });
  const info = await source.comic.loadInfo(url);
  assert.equal(info.title, "Demo");
  assert.deepEqual([...info.chapters.keys()], ["https://www.ikmmh.com/chapter/12/1.html"]);
  assert.deepEqual(calls, [url]);
});

test("MangaDex distinguishes API JSON, browser verification and other HTML", async () => {
  const source = vm.runInNewContext(readFileSync("manga_dex.js", "utf8") + "\nnew MangaDex()", {
    ComicSource: class {},
    fetch: async body => ({ ok: true, status: 200, text: async () => body }),
  });
  const request = source.api.fetchJson;
  assert.equal((await request('{"total":7}')).total, 7);
  await assert.rejects(request(" <title>MangaDex - Browser verification...</title>"), /浏览器验证/);
  await assert.rejects(request("<html>gateway</html>"), /返回了网页/);
  await assert.rejects(request('{"data":'), { name: "SyntaxError" });
});

function readerFixture(file, className, Network, nodes = {}) {
  return vm.runInNewContext(readFileSync(file + ".js", "utf8") + "\nnew " + className + "()", {
    Network, URL, ComicSource: class {},
    ComicDetails: class { constructor(d) { Object.assign(this, d); } },
    Convert: { decodeBase64: x => Buffer.from(x, "base64"), decodeUtf8: x => x.toString() },
    HtmlDocument: class {
      querySelector() { return null; }
      querySelectorAll(key) { return nodes[key] || []; }
    },
  });
}

const episode = "https://www.ikmmh.com/chapter/12/34.html";
const slots = Array.from({ length: 9 }, (_, i) => ({ attributes: {
  "data-chapter-id": "34", "data-aid": "12", "data-pic-index": String(i), "data-ctok": "sample",
} }));

test("ikmmh loads dynamic batches in order with the chapter as referer", async () => {
  const offsets = [];
  const source = readerFixture("ikmmh", "Ikm", {
    get: async () => ({ status: 200, body: "" }),
    post: async (url, headers, body) => {
      assert.equal(headers.Referer, episode);
      assert.equal(url, "https://www.ikmmh.com/api/comic/read/pics");
      const offset = Number(new URLSearchParams(body).get("offset"));
      offsets.push(offset);
      const pic = slots.slice(offset, offset + 5).map((_, i) => ({ pic: "https://example.invalid/" + (i + offset) }));
      return { status: 200, body: JSON.stringify({ code: 1, data: { pic } }) };
    },
  }, { "#imgsec .reader-pic-slot": slots });
  const { images } = await source.comic.loadEp("12", episode);
  assert.deepEqual(offsets, [0, 5]);
  assert.equal(images.length, 9);
  assert.equal(images[8], "https://example.invalid/8");
});

test("ikmmh stops on rejection, throttling or missing pictures", async () => {
  for (const status of [403, 429, 200]) {
    let attempts = 0;
    const source = load("ikmmh.js", "Ikm", { post: async () => {
      attempts++;
      return { status, body: '{"code":1,"data":{"pic":[]}}' };
    } });
    await assert.rejects(source.constructor.readerImages(slots, episode), status === 200 ? /完整/ : new RegExp(status));
    assert.equal(attempts, 1);
  }
});

test("ikmmh preserves legacy chapter image order", async () => {
  const source = readerFixture("ikmmh", "Ikm", { get: async () => ({ status: 200, body: "" }) },
    { "img.lazy": ["one", "two"].map(url => ({ attributes: { "data-src": url } })) });
  assert.deepEqual([...(await source.comic.loadEp("12", episode)).images], ["one", "two"]);
});

test("sisimanhua retries incomplete HTML and timeouts only once", async () => {
  const partial = '<ul class="Drama" id="mh-chapter-list-ol-0"><li>';
  const complete = partial + "</li></ul>";
  for (const first of [partial, new Error("receive timeout")]) {
    const replies = [first, complete];
    const source = readerFixture("sisimanhua", "Sisimanhua", { get: async () => {
      const body = replies.shift();
      if (body instanceof Error) throw body;
      return { status: 200, body };
    } }, { "#mh-chapter-list-ol-0 a": [{ attributes: { href: "/manhua/demo/1.html" }, text: "demo" }] });
    assert.equal((await source.comic.loadInfo("demo")).chapters.size, 1);
    assert.equal(replies.length, 0);
  }
  let count = 0;
  const source = load("sisimanhua.js", "Sisimanhua", { get: async () => ({ status: 200, body: (++count, partial) }) });
  await assert.rejects(source.comic.loadInfo("demo"), /下载不完整/);
  assert.equal(count, 2);
});

test("sisimanhua reports a missing upstream image domain", () => {
  const source = readerFixture("sisimanhua", "Sisimanhua", {});
  const base64 = Buffer.from("https://mhpic./comic/bad.jpg").toString("base64");
  assert.throws(() => source.constructor.decodeImages('qTcms_S_m_murl_e="' + base64 + '"'), /域名不完整/);
});

test("cycomic reads paced images without escaping existing URL codes twice", async () => {
  const source = readerFixture("cycomic", "Cycomic", { get: async () => ({ status: 200, body: "" }) }, {
    "#img-box img, .acgn-reader-chapter__swiper-box img": [{ attributes: {
      "data-km-pace-url": "https://example.invalid/画%20a b.jpg?t=a%2Fb", src: "/static/load.gif",
    } }],
  });
  const { images } = await source.comic.loadEp("1", "2");
  assert.equal(images[0], "https://example.invalid/%E7%94%BB%20a%20b.jpg?t=a%2Fb");
});

test("ikmmh retries an image once without changing its URL or chapter referer", () => {
  const source = load("ikmmh.js", "Ikm", {});
  const url = "https://example.invalid/page.jpg?x=1";
  const config = source.comic.onImageLoad(url, "12", episode);
  const retry = config.onLoadFailed();
  assert.equal(retry.url, url);
  assert.equal(retry.headers.referer, episode);
  assert.equal(retry.onLoadFailed, undefined);
});

test("ikmmh retries a broken chapter connection once, never a rejected response", async () => {
  const { readRequest } = load("ikmmh.js", "Ikm", {}).constructor;
  let attempts = 0;
  const response = await readRequest(async () => {
    if (++attempts === 1) throw new Error("Connection reset by peer");
    return { status: 200 };
  });
  assert.equal(response.status, 200);
  assert.equal(attempts, 2);
  attempts = 0;
  await assert.rejects(readRequest(async () => {
    attempts++;
    throw new Error("connection closed");
  }), /closed/);
  assert.equal(attempts, 2);
  attempts = 0;
  await readRequest(async () => { attempts++; return { status: 429 }; });
  assert.equal(attempts, 1);
});
