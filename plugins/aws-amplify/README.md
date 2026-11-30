# AWS Amplify Plugin

Deploy and host websites and web apps on AWS with AWS Amplify Gen 3, and build their backend.

## Overview

The plugin's skill guides the agent through AWS Amplify Gen 3, which you drive with the
`aws amplifygen3` commands in the AWS CLI:

- **Hosting:** deploy a static site or a server-rendered app (React, Next.js, Nuxt, Astro,
  SvelteKit, Vue, Vite) and get a shareable URL
- **Environments and deploys:** environments, Git, pull request and GitHub Actions deploys,
  rollback and gradual rollouts
- **Configuration:** environment variables, secrets, custom domains, logs, the firewall, VPC
  access and employee-only environments
- **Backend:** managed Postgres, sign-in, row level security, migrations and a local stack

Projects that use AWS Amplify Gen 2 (`amplify/backend.ts`, `npx ampx`) get Gen 2 answers.

## Skills

| Skill         | Description                                                                            |
| ------------- | -------------------------------------------------------------------------------------- |
| `aws-amplify` | Deploys, hosts and operates web apps with AWS Amplify Gen 3, and covers Gen 2 projects |

## MCP Servers

| Server    | Description                                                    |
| --------- | -------------------------------------------------------------- |
| `aws-mcp` | AWS documentation and service guidance via `mcp-proxy-for-aws` |

## Installation

```bash
/plugin marketplace add awslabs/agent-plugins
/plugin install aws-amplify@agent-plugins-for-aws
```

## Examples

- "Deploy my React app to AWS"
- "Host this Next.js site and give me a URL I can share"
- "Add sign-up and a per-user notes table to my app"
- "Set up a preview deploy for every pull request"
- "Why does my deployed site return a 403?"

## Prerequisites

- AWS CLI v2, the latest version (`aws amplifygen3` is part of it), with credentials for the account
  to deploy to
- Node.js 22 or later (22.12 or later for an app with a backend)
- Docker or Finch, for the local backend
- `uv`, which runs the `aws-mcp` server

## Files

- `skills/aws-amplify/SKILL.md` - When to use the skill, its rules, and which reference to read
- `skills/aws-amplify/references/` - One topic per file: hosting, environments, deploys,
  domains, logs, the backend, and Gen 2

## License

Apache-2.0
