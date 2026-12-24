const { execFileSync } = require("node:child_process");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..");

// Only root-level sources are distributed. Exclude templates and tooling.
function isConfigFile(file) {
  return typeof file === "string" && !file.startsWith("_") && !/[\/\\\r\n]/.test(file) && file.endsWith(".js");
}

function listChangedFiles(ref) {
  return execFileSync("git", ["diff", "--name-only", "--no-renames", "-z", `${ref}...HEAD`, "--"], {
    cwd: repoRoot,
    encoding: "utf8",
  }).split("\0").filter(Boolean);
}

module.exports = { isConfigFile, listChangedFiles };
