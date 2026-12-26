const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");

function source(file, name, get, timer = () => {}) {
  const state = {};
  const context = {
    ComicSource: class {
      loadSetting() { return null; }
      loadData(k) { return state[k]; }
      saveData(k, v) { state[k] = v; }
    },
    Network: { get }, setTimeout: timer, console,
  };
  const s = vm.runInNewContext(readFileSync(file + ".js", "utf8") + "\nnew " + name + "()", context);
  Object.defineProperty(s, "headers", { value: {} });
  return s;
}

test("anonymous search rotates after transport and gateway failure, keeps paging and selected mirror", async () => {
  const calls = [];
  const s = source("copy_manga", "CopyManga", async url => {
    calls.push(url);
    if (calls.length === 1) throw Error("reset");
    if (calls.length === 2) return { status: 520 };
    return { status: 200, body: '{"code":200,"results":{"list":[],"total":60}}' };
  });
  s.init();
  const result = await s.search.load("a b", ["name"], 2);
  assert.equal(result.maxPage, 2);
  assert.equal(calls.length, 3);
  assert.match(calls[2], /limit=30&offset=30&q=a%20b&q_type=name/);
  s.author_path_word_dict["demo"] = "a b";
  await s.search.load("作者:demo", [], 1);
  assert.equal(new URL(calls[3]).host, new URL(calls[2]).host);
  assert.match(calls[3], /offset=0&ordering=-datetime_updated&author=a%20b/);
});

test("copy search never retries account requests or explicit site restrictions", async () => {
  for (const status of [401, 403, 429, 210, 200, 503]) {
    let calls = 0;
    const s = source("copy_manga", "CopyManga", async () => {
      calls++;
      return { status, body: '{"code":210,"message":"limited"}' };
    });
    if (status === 503) s.isLogged = true;
    await assert.rejects(s.search.load("sample", [], 1));
    assert.equal(calls, 1);
  }
});

test("copy detail continues to a second mirror after a reset", async () => {
  const hosts = [];
  const s = source("copy_manga", "CopyManga", async url => {
    hosts.push(new URL(url).host);
    if (hosts.length === 1) throw Error("connection reset");
    return { status: 503, body: "" };
  });
  await assert.rejects(s.comic.loadInfo("test"), /503/);
  assert.equal(new Set(hosts).size, 4);
  assert.equal(s.copyRegion, "0");
  assert.equal(s.imageQuality, "1500");
});

test("jm retries an empty public response only for the same chapter", async () => {
  for (const [path, logged, expected] of [
    ["/chapter?id=123", false, 2], ["/album?id=123", false, 1], ["/chapter?id=123", true, 1],
  ]) {
    const calls = [];
    const s = source("jm", "JM", async url => {
      calls.push(url);
      return { status: 200, body: calls.length === 1 ? '{"code":200,"data":[]}' : '{"code":200,"data":"test"}' };
    });
    s.getApiHeaders = () => ({});
    s.convertData = () => "fixture";
    s.isLogged = logged;
    const result = s.get(s.baseUrl + path);
    if (expected === 1) await assert.rejects(result, /Invalid Data/);
    else assert.equal(await result, "fixture");
    assert.equal(calls.length, expected);
    assert.ok(calls.every(url => url.endsWith(path)));
  }
});

test("jm stops on HTTP rejection", async () => {
  for (const status of [401, 403, 429]) {
    let calls = 0;
    const s = source("jm", "JM", async () => { calls++; return { status, body: "{}" }; });
    s.getApiHeaders = () => ({});
    await assert.rejects(s.get(s.baseUrl + "/chapter?id=7"));
    assert.equal(calls, 1);
  }
});

test("ykmh caps retries and propagates persistent upstream failure", async () => {
  for (const status of [200, 520]) {
    let calls = 0;
    const s = source("ykmh", "YKMHSource", async () => ({ status: ++calls === 1 ? 520 : status }), fn => fn());
    const result = s.constructor.fetchPage("https://example.invalid/");
    if (status === 200) assert.equal((await result).status, 200);
    else await assert.rejects(result, /520/);
    assert.equal(calls, 2);
  }
});

test("ManHuaGui retries a disconnected guest search and bounds stalled searches", async () => {
  let alarm;
  const s = source("manhuagui", "ManHuaGui", null, (fn, ms) => {
    assert.equal(ms, 30000);
    alarm = fn;
  });
  let calls = 0;
  s._fetchDoc = async () => {
    if (++calls === 1) throw Error("connection reset");
    return "ok";
  };
  assert.equal(await s._searchDocument("test"), "ok");
  assert.equal(calls, 2);
  s._fetchDoc = () => new Promise(() => {});
  const pending = s._searchDocument("test");
  alarm();
  await assert.rejects(pending, /30 秒/);
});
