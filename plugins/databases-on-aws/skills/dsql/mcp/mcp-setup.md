## Plugin Default Configuration

The plugin includes `awsknowledge` for AWS documentation. The optional `aurora-dsql` server also provides DSQL documentation search and reading when started without a cluster endpoint.

Codex, Copilot CLI, VS Code and Kiro load the portable package, which omits both `aurora-dsql` and `cloudwatch`. To use either one, register its command, arguments and environment in your client's MCP configuration. See the setup instructions for [Codex](platforms/codex.md) and [Kiro](platforms/kiro.md).

### Default Documentation-Only Config

Clients that read the Claude-format `.mcp.json` have this entry for `aurora-dsql`:

```json
{
  "mcpServers": {
    "aurora-dsql": {
      "command": "uvx",
      "args": ["awslabs.aurora-dsql-mcp-server@latest"],
      "env": { "FASTMCP_LOG_LEVEL": "ERROR" },
      "disabled": true
    }
  }
}
```

For database operations, add `--cluster_endpoint`, `--region` and `--database_user` to the server arguments. Add `--allow-writes` if writes are needed. In the Claude-format `.mcp.json` entry, also set `"disabled": false`.

> **One cluster per instance.** `--cluster_endpoint` is a **startup** flag — a running server
> serves exactly the one cluster it launched with. Pointing it at another cluster means editing
> this config and restarting the session. Because of that cost, only use the `aurora-dsql` MCP
> tools when the server is already configured for the cluster you need; if it targets a different
> cluster (or none), prefer the CLI + `psql` path (`scripts/psql-connect.sh`) rather than
> reconfiguring. See "Choosing How to Connect" in [SKILL.md](../SKILL.md). (The CloudWatch server
> below is different — its tools take `region`/`cluster_id` per call, so one running server can
> query clusters in any PromQL-enabled region by passing the region on each call; `AWS_REGION` in
> its config only sets the default.)

---

# MCP Server Setup Instructions

## Prerequisites:

```bash
uv --version
```

**If missing:**

- Install from: [Astral](https://docs.astral.sh/uv/getting-started/installation/)

## General MCP Configuration:

Add the following configuration after checking if the user wants documentation-only functionality
or database operation support too.

### Documentation-Only Configuration

```json
{
  "mcpServers": {
    "aurora-dsql": {
      "command": "uvx",
      "args": [
        "awslabs.aurora-dsql-mcp-server@latest"
      ],
      "env": {
        "FASTMCP_LOG_LEVEL": "ERROR"
      },
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

### Database Operation Support Configuration

```json
{
  "mcpServers": {
    "aurora-dsql": {
      "command": "uvx",
      "args": [
        "awslabs.aurora-dsql-mcp-server@latest",
        "--cluster_endpoint",
        "[your dsql cluster endpoint, e.g. abcdefghijklmnopqrst234567.dsql.us-east-1.on.aws]",
        "--region",
        "[your dsql cluster region, e.g. us-east-1]",
        "--database_user",
        "[your dsql username, e.g. admin]",
        "--profile",
        "[your aws profile name, eg. default]",
        "--allow-writes"
      ],
      "env": {
        "FASTMCP_LOG_LEVEL": "ERROR",
        "REGION": "[your dsql cluster region, eg. us-east-1, only when necessary]",
        "AWS_PROFILE": "[your aws profile name, eg. default]"
      },
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

### Optional Arguments and Environment Variables:

The following args and environment variables are not required, but may be required if the user
has custom AWS configurations or would like to allow/disallow the MCP server mutating their database.

- Arg: `--profile` or Env: `"AWS_PROFILE"` only need
  to be configured for non-default values.
- Env: `"REGION"` when the cluster region management is
  distinct from user's primary region in project/application.
- Arg: `--allow-writes` based on how permissive the user wants
  to be for the MCP server. Always ask the user if writes
  should be allowed.

## CloudWatch MCP Server (System Diagnostics — Workflow 12)

Workflow 12 (System Diagnostics) reads Aurora DSQL Average Active Sessions (AAS) telemetry
through the CloudWatch MCP server's PromQL tools. This is a **separate server** from
`aurora-dsql` — it reads CloudWatch metrics, not the database — so it has its own entry in
`.mcp.json`. The plugin ships it disabled because it needs region and credential details the
plugin can't know in advance. Without it, the workflow uses the AWS CLI for commit and OCC
metrics and asks the user to run the PromQL in CloudWatch Query Studio.

The plugin's `.mcp.json` pre-configures it as:

```json
{
  "mcpServers": {
    "cloudwatch": {
      "command": "uvx",
      "args": ["awslabs.cloudwatch-mcp-server@latest"],
      "env": {
        "FASTMCP_LOG_LEVEL": "ERROR",
        "AWS_REGION": "[your dsql cluster region, e.g. us-east-1 — must be a PromQL-enabled region]",
        "AWS_PROFILE": "[your aws profile name, e.g. default]"
      },
      "disabled": true
    }
  }
}
```

To enable it:

1. Set `AWS_REGION` to the cluster's region and `AWS_PROFILE` to a profile with CloudWatch
   read permissions — `cloudwatch:GetMetricData` and `cloudwatch:ListMetrics` (the actions the
   CloudWatch PromQL query path uses). The server uses the standard AWS credential chain, so
   `--profile` on the command line or `AWS_PROFILE` in `env` both work.
2. In clients that load the portable package, register the `cloudwatch` command, arguments and environment above in the client's MCP configuration. In clients that read the plugin's `.mcp.json`, set `"disabled": false` in its existing entry.

**Workflow 14 (Statement Statistics) uses the same server.** It reads statement statistics with
the same PromQL tools and cluster DPU totals with `get_metric_data`. It also reads the
normalized SQL text from CloudWatch Logs with `execute_log_insights_query` and
`get_logs_insight_query_results`, so the profile also needs `logs:StartQuery` and `logs:GetQueryResults` on the log group
`arn:aws:logs:REGION:ACCOUNT_ID:log-group:/aws/dsql/normalized-sql-text:*`.

**Region matters.** Each query must target the region where the cluster's metrics live (the
cluster's own region). Set `AWS_REGION` to that region for the default, and/or pass `region`
explicitly on each tool call — the PromQL tools accept a per-call `region`, so one running server
can serve clusters in more than one region. Either way, the cluster's region must support CloudWatch
PromQL — check the [supported Regions](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-PromQL.html#CloudWatch-PromQL-Regions).

**Restart after enabling.** MCP tools are registered when the session starts. If you enable
the server (or fix its config) mid-session, its tools (`execute_promql_range_query`,
`get_promql_label_values`, `get_metric_data`, `execute_log_insights_query`, …) will **not** become callable until you
restart the coding assistant — even though `claude mcp list` may already show it as
"Connected". A server that shows Connected but whose tools return "No such tool available" is
the classic symptom of this: restart the session to pick them up.

## Coding Assistant - Custom Instructions

Before proceeding, identify which coding assistant you are adding the MCP server to and
navigate to those custom instructions.

1. [Claude Code](platforms/claude-code.md)
2. [Gemini](platforms/gemini.md)
3. [Codex](platforms/codex.md)
4. [Kiro](platforms/kiro.md)

## Additional Documentation

- [MCP Server Setup Guide](https://awslabs.github.io/mcp/servers/aurora-dsql-mcp-server)
- [DSQL MCP User Guide](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)
