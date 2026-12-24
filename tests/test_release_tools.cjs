const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { mkdtempSync, mkdirSync, copyFileSync, writeFileSync, rmSync } = require("node:fs");
const { tmpdir } = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { purge } = require("../scripts/purge-cdn.cjs");

function repository(t) {
  const cwd = mkdtempSync(path.join(tmpdir(), "source-pr-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const env = { ...process.env, GITHUB_BASE_REF: "" };
  const run = (cmd, ...args) => execFileSync(cmd, args, {
    cwd, env, encoding: "utf8", stdio: "pipe",
  }).trim();
  mkdirSync(path.join(cwd, "scripts"));
  for (const name of ["purge-cdn.cjs", "config-files.cjs", "list-changed-configs.js", "validate-pr-versions.js"]) {
    copyFileSync(path.join("scripts", name), path.join(cwd, "scripts", name));
  }
  const write = (file, data) => writeFileSync(path.join(cwd, file), data);
  function commit() {
    run("git", "add", ".");
    run("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
      "commit", "--quiet", "-m", "fixture");
  }
  run("git", "init", "-q");
  const entries = ["keep", "old"].map(key => ({ key, fileName: key + ".js", version: "1.0" }));
  write("index.json", JSON.stringify(entries));
  for (const entry of entries) write(entry.fileName, 'version = "1.0"');
  commit();
  return { entries, write, commit, run, cwd };
}

test("retiring a source requires removing both entries and purges the old path", t => {
  const { entries, write, commit, run, cwd } = repository(t);
  write("index.json", JSON.stringify(entries.slice(0, 1)));
  write("scripts/tool.js", "void 0");
  commit();
  const validate = () => run(process.execPath, "scripts/validate-pr-versions.js", "HEAD~1");
  assert.throws(validate, /missing entry/);
  rmSync(path.join(cwd, "old.js"));
  commit();
  assert.match(run(process.execPath, "scripts/validate-pr-versions.js", "HEAD~2"), /passed/);
  assert.equal(run(process.execPath, "scripts/list-changed-configs.js", "HEAD~2"), "");
  const assets = before => JSON.parse(run(process.execPath, "-e",
    `console.log(JSON.stringify(require("./scripts/purge-cdn.cjs").changedAssets("${before}", "HEAD")))`));
  assert.deepEqual(assets("HEAD~2"), ["old.js", "index.json"]);
  assert.deepEqual(assets("0".repeat(40)), ["keep.js", "index.json"]);
});

test("renaming a source cannot bypass the version check", t => {
  const { entries, write, commit, run, cwd } = repository(t);
  entries[1].fileName = "new.js";
  write("index.json", JSON.stringify(entries));
  rmSync(path.join(cwd, "old.js"));
  write("new.js", 'version = "1.0"');
  commit();
  assert.throws(() => run(process.execPath, "scripts/validate-pr-versions.js", "HEAD~1"),
    /version must be increased/);
});

test("CDN failures are aggregated after attempting every published file", async () => {
  const calls = [];
  const request = async url => {
    calls.push(url);
    if (calls.length === 2) throw new Error("timeout");
    return { status: calls.length === 1 ? 503 : 200 };
  };
  await assert.rejects(purge(["a b.js", "b.js", "index.json"], "test/repo", request, async () => {}),
    /failed for: a b.js, b.js/);
  assert.equal(calls.length, 3);
  assert.ok(calls[0].endsWith("/a%20b.js"));
  assert.ok(calls[2].endsWith("/index.json"));
});
