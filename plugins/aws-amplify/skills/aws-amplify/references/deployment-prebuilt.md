# Prebuilt Deploys

`deploy --prebuilt` uploads output you built locally and skips the server-side build; it cannot be combined with `--filter`. When browser code calls a backend, export `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY` before the build, or the page has no backend. With a `backend` block, a directory upload adds the `migrations/` folder beside `amplify.jsonc`, and a zip must hold its own.

One artifact serves several environments only when its browser code has no per-environment values: browser variables, and a backend's URL and publishable key (Backend Rule 5), are fixed when it is built (below).

Build locally with the app's `deploy.build` command (for Next.js, `npx @aws-amplifygen3/adapter-nextjs`, which writes `.amplify/`; `npm run build` alone does not), then deploy `deploy.output_directory`, or name a zip file or a path. When browser code calls a backend, use the guarded block below instead: it exports the URL and key first.

```bash
npx @aws-amplifygen3/adapter-nextjs
aws amplifygen3 deploy --prebuilt
aws amplifygen3 deploy --prebuilt dist/build.zip
```

**When browser code calls a backend, export its URL and key before the build.** A server-side build gets `AMPLIFY_BACKEND_URL` and `AMPLIFY_BACKEND_PUBLISHABLE_KEY` from the service; a local build gets them only from your shell or the app's env files (`.env.local` for Next.js), which can hold another environment's values; an exported value wins over a file. Built without them, the browser bundle inlines empty values or a file's ([browser code](backend-page-with-login.md#4-the-backend-url-and-key-in-browser-code)): `deploy --prebuilt` still succeeds and `/health` answers, but every call from the page (sign-in, queries) fails. When browser code calls the backend, read both for the environment you deploy to (when only server code calls it, and the build sees neither an export nor an env file with them, it reads them at runtime and the block above is enough). For another framework, replace `npx @aws-amplifygen3/adapter-nextjs` with the app's `deploy.build` and `.amplify` with its `deploy.output_directory`:

```bash
E=preview
OUT=.amplify
export AMPLIFY_BACKEND_URL="$(aws amplifygen3 backend info -e "$E" --query BackendUrl --output text)"
export AMPLIFY_BACKEND_PUBLISHABLE_KEY="$(aws amplifygen3 backend info -e "$E" --query PublishableKey --output text)"
if [ -z "$AMPLIFY_BACKEND_URL" ] || [ "$AMPLIFY_BACKEND_URL" = None ] || [ -z "$AMPLIFY_BACKEND_PUBLISHABLE_KEY" ] || [ "$AMPLIFY_BACKEND_PUBLISHABLE_KEY" = None ]; then
  echo 'STOP: a value is missing; do not build (on a first deploy, see below)' >&2
elif npx @aws-amplifygen3/adapter-nextjs; then
  if grep -rqF --exclude-dir=node_modules "$AMPLIFY_BACKEND_URL" "$OUT" && grep -rqF --exclude-dir=node_modules "$AMPLIFY_BACKEND_PUBLISHABLE_KEY" "$OUT"; then
    aws amplifygen3 deploy --prebuilt -e "$E"
  else
    echo 'STOP: the build did not inline the backend URL and key; do not deploy' >&2
  fi
else
  echo 'STOP: the build failed; do not deploy' >&2
fi
```

`backend info` needs the backend to exist: on an app's first deploy, which creates it, deploy once, then export, rebuild and deploy again. `PublishableKey` is `None` when `backend info` can't tell which key, and its warning says why ([endpoint](backend-endpoint.md)). The values are per environment, so build once per environment: a bundle built for `preview` calls `preview`'s backend from `production`. They are also per branch. In an environment that also takes git pushes, `backend info -e "$E"` can print a git branch's values, while a CLI `deploy` runs against `source-upload`. There, read them for that branch: `B="$(aws amplifygen3 branch get -e "$E" -n source-upload --query BranchArn --output text)"`, then pass `--branch-arn "$B"` instead of `-e "$E"` to both `backend info` calls.

With no value, `--prebuilt` zips the `deploy.output_directory` from `amplify.jsonc` and includes `amplify.jsonc` in the archive so the service can resolve integrations and route behaviors. With a value, it accepts a directory (zipped automatically) or a zip file, as a relative or absolute path. Prebuilt directory uploads always include `node_modules`: no server-side build reinstalls dependencies. With no build in the service, browser variables (`NEXT_PUBLIC_`, `VITE_`, `PUBLIC_`, and anything the framework config inlines) keep the values your local build saw; the environment's variables reach only server code, at runtime. `--prebuilt` cannot be combined with `--filter` (the monorepo app-root flag). With a backend, a `--prebuilt` directory upload also carries `amplify.jsonc` with its `backend.auth`, and the `migrations/` folder beside `amplify.jsonc` unless the directory has a `migrations/` folder of its own. A zip file is uploaded as it is, so it needs `migrations/` at its root: a zip with no migrations at all is applied as a config-only deployment that runs none, and one that leaves out migrations the environment has already applied is refused. If `amplify.jsonc` has no `backend` block but the app still has a backend, a directory upload carries no `migrations/`, and deploy warns `<project>/migrations/ is not uploaded, because amplify.jsonc declares no backend, so this deploy applies none of its migrations`: add the `backend` block back to apply them.
