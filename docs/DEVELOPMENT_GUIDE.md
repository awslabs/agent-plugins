# Development Guide

This project uses Mise (https://mise.jdx.dev/). At the moment, there is no dedicated development container, thus you need to configure your local development environment following the steps described below.

## Pre-requisites

- [Mise](https://mise.jdx.dev/) >= 2026.2.4

## Preparing your Build Environment

| Action                                                                       |                                                                                                                                                                                                                    |
| :--------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Open the [repository](https://github.com/awslabs/agent-plugins).             | As you are reading this file from the repo, you are probably already there.                                                                                                                                        |
| Using the "fork" button in the upper right, fork the repo into your account. | Some git/GitHub expertise is assumed.                                                                                                                                                                              |
| Clone forked repo to your local development environment.                     | If you wish to work off a branch in your repository, create and clone that branch. You will create a PR back to `main` in the agent-plugins repository eventually, you can do that from fork/main or fork/_branch_ |
| `cd agent-plugins`                                                           | This is the home directory of the repo and where you will open your text editor, run builds, etc.                                                                                                                  |
| `code .`                                                                     | Opens the project in VSCode. You can use the editor of your choice, just adapt this step to your specific use case.                                                                                                |
| `mise install`                                                               | This command will install the tools required for the project and environmental variables                                                                                                                           |

## Claude Code Setup

This project uses Claude Code plugins for development workflows. The project-level `.claude/settings.json` pre-configures enabled plugins via `enabledPlugins`, but you must first register the marketplace(s) it references.

### One-time marketplace setup

Run this once inside a Claude Code session:

```bash
/plugin marketplace add awslabs/agent-plugins
```

After adding the marketplace, the plugins listed in `.claude/settings.json` will activate automatically for this project.

### PR contributor statement

The project-level `attribution.pr` setting automatically appends the required contributor statement to pull request descriptions created by Claude Code, so the `contributorStatement` CI check passes without manual copy-paste.

## Codex Setup

This project also includes Codex plugin packaging for local marketplace-based
testing. The repository provides a Codex marketplace at
`.agents/plugins/marketplace.json` and Codex plugin manifests at
`plugins/*/.codex-plugin/plugin.json`.

### One-time marketplace setup

Open the repository in Codex so it can discover the repo-local marketplace, then
restart Codex if the marketplace does not appear immediately.

After restart, the `Agent Plugins for AWS` marketplace should appear in the
plugin picker and you can install any of the local AWS plugins from there.

### Regenerating Codex manifests

`tools/generate_codex_manifests.py` created the Codex marketplace and the
per-plugin Codex manifests from the Claude ones. It has no interface metadata for
`codebase-documentor-for-aws`, so edit the Codex manifests by hand until
version synchronization is automated. The build checks that versions agree.
See [Plugin Versions](#plugin-versions) and [issue #329](https://github.com/awslabs/agent-plugins/issues/329).

## Agent Plugins Manifests

Each plugin is also packaged for clients that implement the [Agent Plugins specification](https://agent-plugins.org/) (version 1.0.0). The build generates the portable files from the Claude ones, so there is nothing to write by hand:

| Generated file               | Source                                      |
| :--------------------------- | :------------------------------------------ |
| `plugins/<name>/plugin.json` | `plugins/<name>/.claude-plugin/plugin.json` |
| `plugins/<name>/mcp.json`    | `plugins/<name>/.mcp.json`                  |

Commit the generated files with your change: the build in CI fails when they are out of date. To regenerate them without a full build, run `mise run generate:agent-plugins`.

The portable `mcp.json` holds only what the specification can express. A server marked `"disabled": true` is left out, and so is a server whose configuration relies on environment variable expansion such as `${AWS_PROFILE}`. Fields without a portable equivalent, such as `timeout`, are dropped.

### Which files each client loads

Codex, Copilot CLI, VS Code and Kiro prefer the portable manifest to the Claude one. Cursor supports the specification but reads the Claude manifest first. One plugin directory is therefore read in two ways. As of December 2026, from each client's source or documentation:

| Client                                                | Manifest                                                                 | MCP servers | `hooks/hooks.json` |
| :---------------------------------------------------- | :----------------------------------------------------------------------- | :---------- | :----------------- |
| Claude Code, Cursor                                   | `.claude-plugin/plugin.json`                                             | `.mcp.json` | Loaded             |
| Codex 0.147 and later                                 | `plugin.json`, plus the `interface` block of `.codex-plugin/plugin.json` | `mcp.json`  | Not loaded         |
| Copilot CLI 1.0.80 and later, VS Code 1.131 and later | `plugin.json`                                                            | `mcp.json`  | Not loaded         |
| Kiro                                                  | `plugin.json`                                                            | `mcp.json`  | Not loaded         |

For plugin authors this means:

- A change to `.mcp.json` reaches the last three rows through the generated `mcp.json`. Look at the generated file when you add or change a server.
- Hooks and the `.mcp.json` fields `disabled` and `timeout` have no portable equivalent, so they do not reach the clients that read `mcp.json`. Keep what a skill needs to work inside `skills/`.
- A stdio MCP server started from `mcp.json` runs in the plugin directory, not in the user's project.

## Plugin Versions

Clients cache an installed plugin under its version. Changes under `plugins/<name>/` require a version bump, including edits to client instructions such as `POWER.md` and `AGENTS.md`. The exemptions are the two generated manifests and top-level `README.md`, `CHANGELOG.md`, and `CONTRIBUTING.md` files, including localized variants such as `README.ja.md`. Update the following three places using [semantic versioning](https://semver.org/).

1. `plugins/<name>/.claude-plugin/plugin.json`
2. `plugins/<name>/.codex-plugin/plugin.json`
3. The plugin's entry in `.claude-plugin/marketplace.json`

Then run `mise build`. It regenerates `plugins/<name>/plugin.json` and names any place where the version differs. If you change the portable manifest generator, raise the version of every plugin whose generated files change.

The `Require plugin version bump` check runs on every pull request and in the merge queue. To run it before you push:

```bash
mise run validate:version-bump
```

It compares your working tree with the commit where your branch left `upstream/main`, or `origin/main` when there is no `upstream` remote. CI checks the result of merging your branch into the current `main`, so fetch and rebase first to get the same answer. To compare with another revision, pass it as an argument: `mise run validate:version-bump origin/main`.

## Working on Your Contribution

| Action                                            | Explanation                                                                                                                                                                                                                                                                                     |
| :------------------------------------------------ | :---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| (optional)<br/>`git checkout -b your-branch-name` | If you're working in a different branch than main in your forked repo and haven't changed your local branch, now is a good time to do so.                                                                                                                                                       |
| _Do all your code editing_                        | Work with your AI assistant to edit the code, validate and verify.                                                                                                                                                                                                                              |
| `mise build`                                      | This is the build command for the project. It will compile and run all the quality gates, and run the unit and integration tests. If you make any substantive changes to the code, you will almost certainly see some or all of the tests fail. Before you commit, you should run a full build. |

## Security Scanning

### Gitleaks - Secret Detection

This repository uses [gitleaks](https://github.com/gitleaks/gitleaks) to detect secrets and sensitive information in the codebase.

#### Handling False Positives

If gitleaks reports a false positive (e.g., example API keys in documentation, test fixtures), you can add it to the baseline file to suppress future warnings.

1. Run gitleaks locally to generate the baseline:

   ```bash
   gitleaks git --config=.gitleaks.toml --report-format=json . > .gitleaks-baseline.json
   ```

2. Review the generated file to ensure only legitimate false positives are included.

3. Commit the updated `.gitleaks-baseline.json` file.

#### Configuration

Custom rules and allowlists are defined in `.gitleaks.toml`. Common customizations include:

- Excluding paths (vendor directories, generated files)
- Allowlisting specific patterns or files
- Adding custom secret detection rules
