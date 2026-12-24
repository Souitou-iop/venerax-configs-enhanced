#!/usr/bin/env node

const fs = require("node:fs");
const path = require("node:path");
const { isConfigFile, listChangedFiles } = require("./config-files.cjs");
const baseRef = process.env.GITHUB_BASE_REF
  ? `origin/${process.env.GITHUB_BASE_REF}`
  : process.argv[2];

if (!baseRef) {
  console.error("Missing base ref. Set GITHUB_BASE_REF or pass it as the first argument.");
  process.exit(1);
}

for (const file of listChangedFiles(baseRef).filter(isConfigFile).sort()) {
  if (fs.existsSync(path.join(__dirname, "..", file))) console.log(file);
}
