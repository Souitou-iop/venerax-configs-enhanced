const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const test = require("node:test");
const { isConfigFile } = require("../scripts/config-files.cjs");
const sources = require("../index.json");

test("PR checks only treat root source scripts as configs", () => {
  for (const { fileName } of sources) assert.ok(isConfigFile(fileName), fileName);
  for (const file of ["_template_.js", "_venera_.js", "scripts/list-changed-configs.js",
    "tests/demo.js", "index.json"]) {
    assert.equal(isConfigFile(file), false, file);
  }
});

test("README lists each source once at its indexed version", () => {
  const readme = readFileSync("README.md", "utf8");
  const rows = [...readme.matchAll(/<br>`([^`]+)`\s*\|\s*`v([^`]+)`/g)];
  const versions = new Map(rows.map(([, key, version]) => [key, version]));
  assert.equal(rows.length, sources.length);
  for (const { key, version } of sources) assert.equal(versions.get(key), version, key);
  assert.ok(readme.includes(`(${sources.length} 个正式维护源)`));
});

test("index and script updates stay in this source repository", () => {
  const base = "https://cdn.jsdelivr.net/gh/Souitou-iop/venerax-configs-enhanced@";
  for (const { fileName, key, version, url } of sources) {
    const ref = key === "Komiic" ? "v" + version : "main";
    assert.equal(url, base + ref + "/" + fileName, key);
    const script = readFileSync(fileName, "utf8");
    const scriptUrl = script.match(/^\s*url\s*=\s*["']([^"']+)["']/m)?.[1];
    assert.equal(scriptUrl, base + "main/" + fileName, key);
  }
});
