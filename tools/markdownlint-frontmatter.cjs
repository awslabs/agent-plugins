/**
 * Custom markdownlint rule: skill-frontmatter
 * Validates SKILL.md files have required frontmatter fields.
 *
 * Required:
 * - name: skill identifier (kebab-case)
 * - description: when to use this skill (min 20 chars)
 *
 * Also enforces a property whitelist per skill-frontmatter.schema.json.
 */

"use strict";

const path = require("path");
const fs = require("fs");

// Allowed frontmatter properties — derived from skill-frontmatter.schema.json
// at runtime to avoid drift between the schema and this rule.
function loadAllowedProperties() {
  const fallback = new Set([
    "name",
    "description",
    "context",
    "agent",
    "model",
    "allowed-tools",
    "argument-hint",
    "user-invocable",
    "disable-model-invocation",
    "license",
    "compatibility",
    "metadata",
  ]);

  try {
    const schemaPath = path.resolve(__dirname, "..", "schemas", "skill-frontmatter.schema.json");
    // nosemgrep: gitlab.eslint.detect-non-literal-fs-filename
    const schema = JSON.parse(fs.readFileSync(schemaPath, "utf8"));
    if (schema && schema.properties && typeof schema.properties === "object") {
      return new Set(Object.keys(schema.properties));
    }
  } catch {
    // Fall back to hardcoded set if schema can't be read
  }

  return fallback;
}

const ALLOWED_PROPERTIES = loadAllowedProperties();

// Check common non-string YAML values on direct children of a block mapping.
// Other YAML forms (e.g. block lists and aliases) require a full parser.
function nonStringMetadataLine(lines) {
  const start = lines.findIndex((line) => /^metadata:/.test(line));
  if (start < 0 || /^metadata:[ \t]*\[/.test(lines[start])) {
    return start;
  }

  let entryIndent;
  for (const [offset, line] of lines.slice(start + 1).entries()) {
    const content = line.trimStart();
    if (!content || content.startsWith("#")) {
      continue;
    }
    const indent = line.length - content.length;
    if (indent === 0) {
      break;
    }
    entryIndent ??= indent;
    if (indent !== entryIndent) {
      continue; // Includes the contents of a block scalar.
    }

    const pair = content.match(/^[\w-]+:[ \t]+(.*)$/);
    if (pair) {
      const value = pair[1].replace(/[ \t]+#.*$/, "").trimEnd();
      const scalar = /^(?:true|false|null|~|[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)$/;
      if (value.startsWith("[") || value.startsWith("{") || scalar.test(value)) {
        return start + 1 + offset;
      }
    }
  }
  return -1;
}

module.exports = {
  names: ["skill-frontmatter", "SKILL002"],
  description: "SKILL.md files must have required frontmatter fields",
  tags: ["skill", "frontmatter"],
  parser: "none",
  function: function skillFrontmatter(params, onError) {
    // Only apply to SKILL.md files
    if (!params.name.endsWith("SKILL.md")) {
      return;
    }

    // Access frontmatter lines (markdownlint strips frontmatter from params.lines)
    const frontMatterLines = params.frontMatterLines || [];

    // Check for frontmatter presence
    if (frontMatterLines.length === 0) {
      onError({
        lineNumber: 1,
        detail: "SKILL.md must have YAML frontmatter (---)",
        context: "Missing frontmatter",
      });
      return;
    }

    // Join frontmatter lines (excluding the --- delimiters)
    const frontmatter = frontMatterLines
      .filter((line) => line !== "---")
      .join("\n");

    // Check for name field
    const nameMatch = frontmatter.match(/^name:\s*(.+)$/m);
    if (!nameMatch) {
      onError({
        lineNumber: 2,
        detail: 'Frontmatter must include "name" field',
        context: "Missing name",
      });
    } else {
      const name = nameMatch[1].trim().replace(/^["']|["']$/g, "");
      // Validate kebab-case
      if (!/^[a-z][a-z0-9-]*$/.test(name)) {
        onError({
          lineNumber: 2,
          detail: `Skill name must be kebab-case: "${name}"`,
          context: "Invalid name format",
        });
      }
      // Validate max length (64 chars per Anthropic spec)
      if (name.length > 64) {
        onError({
          lineNumber: 2,
          detail: `Skill name exceeds 64 characters (current: ${name.length})`,
          context: "Name too long",
        });
      }
      // Check for reserved words (anthropic, claude)
      if (/\b(anthropic|claude)\b/i.test(name)) {
        onError({
          lineNumber: 2,
          detail: `Skill name cannot contain reserved words "anthropic" or "claude": "${name}"`,
          context: "Reserved word in name",
        });
      }
      // Check for consecutive hyphens
      if (/--/.test(name)) {
        onError({
          lineNumber: 2,
          detail: `Skill name cannot contain consecutive hyphens: "${name}"`,
          context: "Consecutive hyphens",
        });
      }
      // Check for XML tags in name
      if (/<[^>]+>/.test(name)) {
        onError({
          lineNumber: 2,
          detail: `Skill name cannot contain XML tags: "${name}"`,
          context: "XML tag in name",
        });
      }
      // Check that name matches parent directory (AgentSkills.io spec)
      const dirName = path.basename(path.dirname(params.name));
      if (name !== dirName) {
        onError({
          lineNumber: 2,
          detail: `Skill name "${name}" must match directory name "${dirName}"`,
          context: "Name/directory mismatch",
        });
      }
    }

    // Check for description field
    const descMatch = frontmatter.match(/^description:\s*(.+)$/m);
    // Also check for multiline description with >
    const descMultilineMatch = frontmatter.match(
      /^description:\s*>\s*\n([\s\S]*?)(?=\n[a-z-]+:|$)/m
    );

    if (!descMatch && !descMultilineMatch) {
      onError({
        lineNumber: 2,
        detail: 'Frontmatter must include "description" field',
        context: "Missing description",
      });
    } else {
      let description = "";
      if (descMultilineMatch) {
        description = descMultilineMatch[1].replace(/\n\s*/g, " ").trim();
      } else if (descMatch) {
        description = descMatch[1].trim().replace(/^["']|["']$/g, "");
      }

      if (description.length < 20) {
        onError({
          lineNumber: 2,
          detail: `Description should be at least 20 characters (current: ${description.length})`,
          context: "Description too short",
        });
      }
      // Validate max length (1024 chars per Anthropic spec)
      if (description.length > 1024) {
        onError({
          lineNumber: 2,
          detail: `Description exceeds 1024 characters (current: ${description.length})`,
          context: "Description too long",
        });
      }
      // Check for XML tags in description
      if (/<[^>]+>/.test(description)) {
        onError({
          lineNumber: 2,
          detail: "Description cannot contain XML tags",
          context: "XML tag in description",
        });
      }
    }

    const metadataLine = nonStringMetadataLine(frontMatterLines);
    if (metadataLine >= 0) {
      onError({
        lineNumber: metadataLine + 1,
        detail: "Metadata must map keys to strings. Quote numbers and booleans and write tag lists as comma-separated text.",
        context: "Non-string metadata value",
      });
    }

    // Check for non-spec frontmatter properties
    const topLevelKeys = frontmatter.match(/^[a-z][\w-]*(?=:)/gm) || [];
    for (const key of topLevelKeys) {
      if (!ALLOWED_PROPERTIES.has(key)) {
        onError({
          lineNumber: 2,
          detail: `Non-spec frontmatter property: "${key}" (allowed: ${[...ALLOWED_PROPERTIES].sort().join(", ")})`,
          context: "Unknown property",
        });
      }
    }
  },
};
