# Prebuilt Deploys and CI/CD

`deploy --prebuilt` skips the server-side build and cannot be combined with `--filter`; with a backend, a directory upload adds the `migrations/` folder beside `amplify.jsonc`, and a zip must hold its own. For deploy-on-push prefer native git deploys (`app edit --git`: connecting points production at the production branch and preview at every other branch); GitHub Actions sign in with OIDC and `role-to-assume`.

## Contents

- [Prebuilt Asset Deployment](#prebuilt-asset-deployment)
- [CI/CD Patterns](#cicd-patterns)
  - [Native git deploys (no CI required)](#native-git-deploys-no-ci-required)
  - [GitHub Actions](#github-actions)

## Prebuilt Asset Deployment

Skip the server-side build by deploying prebuilt assets. One artifact serves several environments only when its browser code has no per-environment values: browser variables, and a backend's URL and publishable key (Backend Rule 5), are fixed when it is built (below).

```bash
# Build locally with the app's deploy.build command, then deploy deploy.output_directory
npx @aws-amplifygen3/adapter-nextjs  # Next.js: writes .amplify/ (`npm run build` alone does not)
aws amplifygen3 deploy --prebuilt

# Deploy from a specific zip file
aws amplifygen3 deploy --prebuilt build.zip

# Deploy from a path
aws amplifygen3 deploy --prebuilt dist/build.zip -e production   # after the user confirms
```

With no value, `--prebuilt` zips the `deploy.output_directory` from `amplify.jsonc` and includes `amplify.jsonc` in the archive so the service can resolve integrations and route behaviors. With a value, it accepts a directory (zipped automatically) or a zip file, as a relative or absolute path. Prebuilt directory uploads always include `node_modules`: no server-side build reinstalls dependencies. With no build in the service, browser variables (`NEXT_PUBLIC_`, `VITE_`, `PUBLIC_`) keep the values your local build saw; the environment's variables reach only server code, at runtime. `--prebuilt` cannot be combined with `--filter` (the monorepo app-root flag). With a backend, a `--prebuilt` directory upload also carries `amplify.jsonc` with its `backend.auth`, and the `migrations/` folder beside `amplify.jsonc` unless the directory has a `migrations/` folder of its own. A zip file is uploaded as it is, so it needs `migrations/` at its root: a zip with no migrations at all is applied as a config-only deployment that runs none, and one that leaves out migrations the environment has already applied is refused. If `amplify.jsonc` has no `backend` block but the app still has a backend, a directory upload carries no `migrations/`, and deploy warns `<project>/migrations/ is not uploaded, because amplify.jsonc declares no backend, so this deploy applies none of its migrations`: add the `backend` block back to apply them.

## CI/CD Patterns

There are two ways to deploy on a push. Reach for the native one first.

| | Native git deploys | GitHub Actions (or another CI) |
|---|---|---|
| Setup | One CLI command, no workflow file | A workflow file plus an IAM role for it to assume |
| Credentials | None to manage — Amplify Gen 3 uses its own repository connection | Short-lived, through GitHub's OIDC token and `role-to-assume` |
| Build | Server-side, in Amplify Gen 3's build environment | Wherever you choose (CI runner, or Amplify Gen 3) |
| Use when | A push to a branch should deploy that branch | You need steps Amplify Gen 3 doesn't run: tests as a gate, artifact reuse across environments (with no per-environment browser values), matrix builds, manual approval between stages |

### Native git deploys (no CI required)

Connect the repository:

```bash
aws amplifygen3 app edit --git https://github.com/acme/my-app --git-branch main
```

Connecting points production at `main` and preview at every other branch, so a push to `main` deploys to `production`. An environment keeps a deploy trigger that was turned off: if production doesn't deploy on push, run `aws amplifygen3 env edit --deploy-on-push enable --env production`. See [core-git.md](core-git.md) "Git connection" and [core-env.md](core-env.md) "Branch tracking", and [pull-request-deployments.md](pull-request-deployments.md) for PR previews.

The two approaches can coexist: an environment can deploy automatically from a tracked branch while another is driven by a workflow, and `aws amplifygen3 deploy` keeps working either way.

### GitHub Actions

A runner needs an AWS CLI v2 recent enough to have `aws amplifygen3`: a runner image's preinstalled one can be older, so the job below updates it. `@aws-amplifygen3/*` packages install from the public npm registry, so `npm ci` needs no registry setup.

The workflow signs in with GitHub's OIDC token and an IAM role it assumes (`role-to-assume`), so no long-lived AWS keys sit in CI secrets:

```yaml
name: Deploy to Amplify Gen 3
on:
  push:
    branches: [main]

permissions:
  id-token: write   # lets the job request GitHub's OIDC token
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1   # v7.0.1, pinned to a commit
        with:
          persist-credentials: false                # no git token left on the runner
      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1   # v7.1.0
        with:
          node-version: "22"
      - run: npm ci
      - run: npm test                                  # the gate
      - run: |                                          # the latest AWS CLI v2, outside the checkout that deploy uploads
          cd "$RUNNER_TEMP"
          curl -sSfo awscliv2.zip https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip   # -aarch64 on an Arm runner
          unzip -q awscliv2.zip && sudo ./aws/install --update
          aws --version && aws amplifygen3 help > /dev/null
      - uses: aws-actions/configure-aws-credentials@dc15517bef6b1d2dbba9c6871a971c61ecfbc08e   # v6.3.2
        with:
          role-to-assume: arn:aws:iam::123456789012:role/github-deploy
          aws-region: us-east-2                       # the Region the app lives in
      - run: aws amplifygen3 deploy -e production
```

The role needs a trust policy limited to this repository and branch, and a permissions policy for one environment: [deployment-ci-role.md](deployment-ci-role.md). Creating them waits for the user's yes, like any IAM resource.

The job deploys the app its checkout's `amplify.jsonc` names, so commit the file: without it, `deploy` in CI exits `252` (`APP_NAME_NOT_CONFIRMED`) unless `--app` or `--yes` is passed, so pass `--app <name>`.

For an app with no per-environment browser values, to build once and deploy the same artifact to several environments: run the app's `deploy.build` command (`npx @aws-amplifygen3/adapter-nextjs` for Next.js) in one job and upload `deploy.output_directory` with `actions/upload-artifact` (with `include-hidden-files: true` for `.amplify`: the action skips files in folders whose name starts with `.`); each later job assumes its own environment's role ([deployment-ci-role.md](deployment-ci-role.md)), checks out the repository (for `amplify.jsonc`), downloads the artifact and runs `aws amplifygen3 deploy --prebuilt -e staging`, then `-e production` in a job with a GitHub `environment:` approval gate. With a backend, the checkout also supplies the `migrations/` folder that `deploy --prebuilt` adds to the directory upload; such an app fits this pattern only when just server code calls the backend, since server code reads the environment's values at runtime. For any other app, deploy each environment from source, so the build service builds it with that environment's values, or build in each environment's job with the values saved as GitHub environment variables. A person reads a backend's URL and key with `aws amplifygen3 backend info -e <env> --output json` (`BackendUrl`, `PublishableKey`): the CI role in [deployment-ci-role.md](deployment-ci-role.md) cannot run it.
