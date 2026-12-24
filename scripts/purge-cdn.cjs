const { execFileSync } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");
const { isConfigFile } = require("./config-files.cjs");

function git(...args) {
  return execFileSync("git", args, { encoding: "utf8" });
}

function publishedFiles(ref) {
  const entries = JSON.parse(git("show", `${ref}:index.json`));
  return entries.map(entry => entry.fileName).filter(isConfigFile);
}

function changedAssets(before, after) {
  const current = publishedFiles(after);
  if (/^0+$/.test(before)) return [...current, "index.json"];

  // Include previously distributed paths on rename or removal. Refresh the index last.
  const published = new Set([...current, ...publishedFiles(before)]);
  const changed = git("diff", "--name-only", "--no-renames", "-z", before, after, "--").split("\0");
  const assets = changed.filter(file => published.has(file));
  if (changed.includes("index.json")) assets.push("index.json");
  return assets;
}

async function purge(assets, repo, request = fetch, pause = delay) {
  const failed = [];
  for (const file of assets) {
    const url = `https://purge.jsdelivr.net/gh/${repo}@main/${encodeURIComponent(file)}`;
    try {
      const response = await request(url, { redirect: "manual", signal: AbortSignal.timeout(10000) });
      await response.body?.cancel();
      if (![200, 201, 303].includes(response.status)) throw new Error(`HTTP ${response.status}`);
      console.log(`Purged ${file}`);
    } catch (error) {
      failed.push(file);
      console.error(`Failed to purge ${file}: ${error.message}`);
    }
    await pause(500);
  }
  if (failed.length) throw new Error(`CDN purge failed for: ${failed.join(", ")}`);
}

if (require.main === module) {
  const { BEFORE, GITHUB_SHA, GITHUB_REPOSITORY } = process.env;
  if (!BEFORE || !GITHUB_SHA || !GITHUB_REPOSITORY) throw new Error("Missing push metadata");
  const assets = changedAssets(BEFORE, GITHUB_SHA);
  if (!assets.length) console.log("No distributed files changed.");
  purge(assets, GITHUB_REPOSITORY).catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = { changedAssets, purge };
