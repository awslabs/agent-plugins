/**
 * Cross-reference validation for Agent Plugins for AWS
 *
 * Validates relationships between manifest files:
 * - marketplace.json plugins[] -> plugin directories exist
 * - marketplace.json plugins[].name -> plugin.json name
 * - Plugin directories are not symlinks (security)
 * - A plugin declares the same version in every manifest and marketplace entry
 * - Warns if plugin has no skills/ directory
 */

"use strict";

const fs = require("fs");
const path = require("path");

const CLAUDE_MARKETPLACE_PATH = ".claude-plugin/marketplace.json";
const CODEX_MARKETPLACE_PATH = ".agents/plugins/marketplace.json";
const PLUGINS_ROOT = "plugins";
// The manifests a plugin directory can hold: Claude, Codex, and the portable one.
const MANIFESTS = [[".claude-plugin", "plugin.json"], [".codex-plugin", "plugin.json"], ["plugin.json"]];

const BASE_DIR = path.resolve(process.cwd(), PLUGINS_ROOT);
let validationErrors = [];
let validationWarnings = [];
// plugin name -> Map(file -> version), filled while the marketplaces are validated
const versions = new Map();

/**
 * Resolve and validate path stays under BASE_DIR (path traversal protection).
 * Returns normalized absolute path, or null if invalid.
 */
function resolvePathUnderBase(relativePath) {
  if (!relativePath || typeof relativePath !== "string") return null;
  const normalized = path.normalize(relativePath.replace(/^\.\//, "").replace(/\/$/, ""));
  if (normalized.startsWith("..") || path.isAbsolute(normalized)) return null;
  const fullPath = path.resolve(process.cwd(), normalized);
  const baseResolved = path.resolve(BASE_DIR);
  if (!fullPath.startsWith(baseResolved)) return null;
  return fullPath;
}

function error(message) {
  validationErrors.push(message);
  console.error(`ERROR: ${message}`);
}

function warn(message) {
  validationWarnings.push(message);
  console.warn(`WARNING: ${message}`);
}

function info(message) {
  console.log(`INFO: ${message}`);
}

function validateMarketplace(marketplacePath, manifestPathParts) {
  // Check marketplace.json exists
  // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename -- callers pass hardcoded constants, not user input
  if (!fs.existsSync(marketplacePath)) {
    error(`Marketplace file not found: ${marketplacePath}`);
    return;
  }

  let marketplace;
  try {
    // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename -- callers pass hardcoded constants, not user input
    marketplace = JSON.parse(fs.readFileSync(marketplacePath, "utf8"));
  } catch (e) {
    error(`Failed to parse ${marketplacePath}: ${e.message}`);
    return;
  }

  // Check plugins array exists
  if (!marketplace.plugins || !Array.isArray(marketplace.plugins)) {
    error(`${marketplacePath} must have a "plugins" array`);
    return;
  }

  // Empty plugins array is valid
  if (marketplace.plugins.length === 0) {
    info(`No plugins defined in ${marketplacePath}`);
    return;
  }

  // Validate each plugin
  for (const plugin of marketplace.plugins) {
    validatePlugin(plugin, marketplacePath, manifestPathParts);
  }
}

function validatePlugin(plugin, marketplacePath, manifestPathParts) {
  if (!plugin || typeof plugin !== "object" || Array.isArray(plugin)) {
    error(`Invalid plugin entry in ${marketplacePath}: expected an object but got ${JSON.stringify(plugin)}`);
    return;
  }

  const pluginName = plugin.name;
  if (!pluginName) {
    error(`Plugin entry missing "name" field in ${marketplacePath}`);
    return;
  }

  info(`Validating plugin: ${pluginName} (${marketplacePath})`);

  const source =
    typeof plugin.source === "string"
      ? plugin.source
      : plugin.source?.path || `${PLUGINS_ROOT}/${pluginName}`;
  const pluginDir = resolvePathUnderBase(source);
  if (pluginDir === null) {
    error(`Invalid or disallowed plugin path (path traversal): ${source}`);
    return;
  }

  // Check 1: Plugin directory exists
  if (!fs.existsSync(pluginDir)) { // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
    error(`Plugin directory not found: ${pluginDir} (referenced by "${pluginName}" in ${marketplacePath})`);
    return;
  }

  // Check 2: Directory is not a symlink (security)
  const stats = fs.lstatSync(pluginDir); // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
  if (stats.isSymbolicLink()) {
    error(`Plugin directory cannot be a symlink: ${pluginDir} (security risk)`);
    return;
  }

  // Check 3: Directory name matches plugin name
  const dirName = path.basename(pluginDir);
  if (dirName !== pluginName) {
    error(`Directory name "${dirName}" doesn't match plugin name "${pluginName}" in marketplace.json`);
  }

  // Check 4: plugin.json exists
  // nosemgrep: javascript.lang.security.audit.path-traversal.path-join-resolve-traversal.path-join-resolve-traversal
  const pluginJsonPath = path.join(pluginDir, ...manifestPathParts);
  if (!fs.existsSync(pluginJsonPath)) { // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
    error(`plugin.json not found: ${pluginJsonPath}`);
    return;
  }

  // Check 5: plugin.json name matches marketplace.json name
  let pluginJson;
  try {
    pluginJson = JSON.parse(fs.readFileSync(pluginJsonPath, "utf8")); // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
  } catch (e) {
    error(`Failed to parse ${pluginJsonPath}: ${e.message}`);
    return;
  }

  if (pluginJson.name !== pluginName) {
    error(`Name mismatch: ${marketplacePath} says "${pluginName}", but ${pluginJsonPath} says "${pluginJson.name}"`);
  }

  // Check 6: versions are recorded here and compared once every marketplace is read
  if (pluginJson.version === undefined) {
    error(`Missing "version" for "${pluginName}" in ${path.relative(process.cwd(), pluginJsonPath)}`);
  }
  if (plugin.version !== undefined) {
    recordVersion(pluginName, marketplacePath, plugin.version);
  }
  // Every manifest in the directory counts, whichever marketplace lists the plugin.
  for (const parts of MANIFESTS) {
    // nosemgrep: javascript.lang.security.audit.path-traversal.path-join-resolve-traversal.path-join-resolve-traversal
    const manifestPath = path.join(pluginDir, ...parts);
    let version;
    try {
      version = JSON.parse(fs.readFileSync(manifestPath, "utf8")).version; // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
    } catch {
      continue; // absent, or already reported for the marketplace that names it
    }
    if (version !== undefined) {
      recordVersion(pluginName, path.relative(process.cwd(), manifestPath), version);
    }
  }

  // Check 7: skills/ directory exists (warning only)
  // nosemgrep: javascript.lang.security.audit.path-traversal.path-join-resolve-traversal.path-join-resolve-traversal
  const skillsDir = path.join(pluginDir, "skills");
  if (!fs.existsSync(skillsDir)) { // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
    warn(`Plugin "${pluginName}" has no skills/ directory`);
  } else if (!fs.statSync(skillsDir).isDirectory()) { // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename, javascript.lang.security.audit.detect-non-literal-fs-filename.detect-non-literal-fs-filename
    warn(`Plugin "${pluginName}": skills is not a directory`);
  }
}

function recordVersion(pluginName, file, version) {
  if (!versions.has(pluginName)) versions.set(pluginName, new Map());
  versions.get(pluginName).set(file, version);
}

// A version raised in one file but not the others ships the old version to some clients.
function validateVersionSync() {
  for (const [pluginName, files] of versions) {
    if (new Set(files.values()).size > 1) {
      const detail = [...files].map(([file, version]) => `${file} says ${version}`).join(", ");
      error(`Version mismatch for "${pluginName}": ${detail}`);
    }
  }
}

// Run validation
console.log("=== Cross-Reference Validation ===\n");
validateMarketplace(CLAUDE_MARKETPLACE_PATH, [".claude-plugin", "plugin.json"]);
validateMarketplace(CODEX_MARKETPLACE_PATH, [".codex-plugin", "plugin.json"]);
validateVersionSync();

// Summary
console.log("\n=== Summary ===");
console.log(`Errors: ${validationErrors.length}`);
console.log(`Warnings: ${validationWarnings.length}`);

// Exit with error code if any errors
if (validationErrors.length > 0) {
  process.exit(1);
}
