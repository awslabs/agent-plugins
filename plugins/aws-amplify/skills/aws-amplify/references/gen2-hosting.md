# Gen 2: Amplify Hosting, Environments, Custom Domains, Rollback

`aws amplify create-app`, an IAM service role, `create-branch` and `start-job`, with an `amplify.yml` whose backend phase runs `npx ampx pipeline-deploy`; each Git branch deploys its own backend. Common mistakes: no IAM service role; wrong `baseDirectory` (blank page); `appRoot` with a leading slash; committed `amplify_outputs.json`; reused `package.json` name; hardcoded or echoed secrets; sandbox secrets expected in hosted branches.

## Amplify Hosting

Check `npx ampx --version`, `aws sts get-caller-identity`, Node.js `^18.19.0 || ^20.6.0 || >=22` and `.gitignore` first. Builds are framework-aware (from `package.json`) and serve Next.js SSR with no manual CloudFront. URL: `https://<branch>.<app-id>.amplifyapp.com`.

```bash
  # 1. App. --repository takes the repository's URL, https://github.com/<user>/<repo>
  # --platform WEB_COMPUTE for server-side rendering (Next.js SSR); WEB for a static site.
  # First the user installs the Amplify GitHub App on the repository's account, selecting the repository
  # (https://github.com/apps/aws-amplify-<region>/installations/new), and creates a personal access token
  # with the admin:repo_hook scope. The token comes from a file outside the project, never the command line:
  # the user saves it to ~/.amplify-gh-token (mode 600, no trailing newline); you never see it.
APP_ID=$(aws amplify create-app --name my-app --platform WEB_COMPUTE \
  --repository "https://github.com/<user>/<repo>" \
  --access-token file://"$HOME/.amplify-gh-token" --query 'app.appId' --output text)
rm -f "$HOME/.amplify-gh-token"

  # 2. IAM service role (IAM resources: after the user's yes): all three steps required, else deploys fail with AccessDeniedException
ROLE_NAME="AmplifyBackendRole-${APP_ID}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
APP_ARN=$(aws amplify get-app --app-id "$APP_ID" --query 'app.appArn' --output text)
  # Only Amplify, for this app's branches in this account, may assume the role (confused-deputy protection;
  # the Amplify user guide's aws:SourceArn is the branch ARN)
aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document "$(jq -n \
  --arg acct "$ACCOUNT" --arg arn "${APP_ARN}/branches/*" \
  '{Version: "2012-10-17", Statement: [{Effect: "Allow", Principal: {Service: "amplify.amazonaws.com"},
    Action: "sts:AssumeRole", Condition: {StringEquals: {"aws:SourceAccount": $acct}, ArnLike: {"aws:SourceArn": $arn}}}]}')"
  # AmplifyBackendDeployFullAccess is the AWS managed policy for Gen 2 backend deploys. It manages the account's
  # amplify-* stacks and /amplify/* parameters, updates AppSync APIs and amplify-* Lambda functions itself, and
  # lets the CDK assume its deploy role. The CDK execution role creates the backend's resources, and it has
  # AdministratorAccess by default. To narrow that, bootstrap with a narrower policy and a permissions boundary
  # (cdk bootstrap --cloudformation-execution-policies <arn> --custom-permissions-boundary <name>): it applies
  # to every CDK app in the account and Region, so check their deploys. Attach it only to the role that deploys
  # the backend: this one, or the CI role of gen2.md's "With Gen 3 hosting".
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmplifyBackendDeployFullAccess
ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)
aws amplify update-app --app-id "$APP_ID" --iam-service-role-arn "$ROLE_ARN"

  # 3. Branch; 4. build (after amplify.yml is pushed); 5. check
aws amplify create-branch --app-id "$APP_ID" --branch-name main
aws amplify start-job --app-id "$APP_ID" --branch-name main --job-type RELEASE
aws amplify list-jobs --app-id "$APP_ID" --branch-name main --query 'jobSummaries[0].status'
```

`amplify.yml` at the project root; `npx ampx pipeline-deploy` deploys the backend and generates `amplify_outputs.json` in the build:

```yaml
version: 1
backend:
  phases:
    build:
      commands:
        - npm ci --cache .npm --prefer-offline
        - npx ampx pipeline-deploy --branch $AWS_BRANCH --app-id $AWS_APP_ID
frontend:
  phases:
    build:
      commands:
        - npm ci
        - npm run build
  artifacts:
    baseDirectory: dist   # per framework
    files:
      - '**/*'
  cache:
    paths:
      - .npm/**/*
      - node_modules/**/*
```

- `baseDirectory` MUST match the framework: Vite (React/Vue) `dist`, CRA `build`, Next.js 14+ `.next`, a static export with `output: 'export'` included (Amplify Hosting builds it on the `WEB_COMPUTE` platform, not from Next.js's `out` folder), Next.js 13 or earlier with `next export` `out`, Angular `dist/<project-name>/browser`. A wrong value silently deploys a blank page.
- Amplify Hosting sets `$AWS_BRANCH` and `$AWS_APP_ID`; other CI (GitHub Actions, CodePipeline) MUST set them or equivalents.
- Monorepo: `amplify.yml` lists each app under `applications:`, each with an `appRoot` (`appRoot: packages/web`, NO leading slash) equal to the app's `AMPLIFY_MONOREPO_APP_ROOT` environment variable; the console sets that variable, `create-app` does not (pass `--environment-variables AMPLIFY_MONOREPO_APP_ROOT=packages/web`). Commands run inside `appRoot`: to run `npm ci` and the build at the repo root, set the app's `frontend.buildPath: /` (`baseDirectory` is then relative to the root, such as `packages/web/dist`). Only ONE app runs `pipeline-deploy`; the others run `npx ampx generate outputs --app-id <backend-app-id> --branch <branch>`.

## Environments, custom domains, rollback

Each Git branch deploys independently with its own backend (Cognito pool, AppSync API, DynamoDB tables); a secret applies to all branches or only to the ones you pick ([Secrets](gen2-sandbox-secrets.md#secrets-and-environment-variables)).

```bash
git checkout -b staging && git push origin staging
aws amplify create-branch --app-id "$APP_ID" --branch-name staging
aws amplify start-job --app-id "$APP_ID" --branch-name staging --job-type RELEASE

aws amplify create-domain-association --app-id "$APP_ID" --domain-name example.com \
  --sub-domain-settings '[{"prefix": "", "branchName": "main"}, {"prefix": "staging", "branchName": "staging"}]'
aws amplify get-domain-association --app-id "$APP_ID" --domain-name example.com   # status
```

- Custom domains: Amplify provisions the SSL certificate; you MUST add the CNAME records it returns to DNS for verification.
- Rollback: `git revert --no-edit <bad-commit> && git push origin main` (add `-m 1` when it is a merge commit, as on a repository that merges PRs; the push triggers a build; production after the user's yes). That build also deploys the backend from the reverted code: a model or resource the bad commit added is deleted, with its data, unless deletion protection or a retain removal policy keeps it, so say so first. With auto-build off, run `aws amplify start-job ... --job-type RELEASE` after the push: on its own it rebuilds the branch's latest commit, the one being rolled back.
