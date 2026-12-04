# The GitHub Actions Deploy Role

The IAM role a GitHub Actions workflow assumes to run `aws amplifygen3 deploy` ([deployment-ci-cd.md](deployment-ci-cd.md#github-actions)): its trust policy and a permissions policy limited to one environment. Creating the OIDC provider and the role waits for the user's yes.

## Trust policy

The role's trust policy must limit it to this repository and branch: any GitHub repository's workflow can get a token with this audience, so without the `sub` condition any of them could assume the role. It needs GitHub's OIDC provider (`token.actions.githubusercontent.com`, audience `sts.amazonaws.com`) registered in IAM:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": { "StringEquals": {
      "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
      "token.actions.githubusercontent.com:sub": "repo:acme/my-app:ref:refs/heads/main"
    } }
  }]
}
```

A job with a GitHub `environment:` sends `repo:<owner>/<repo>:environment:<name>` as `sub` instead; a role that several such jobs use lists each value.

## Permissions policy

Every push the trust policy admits can use this role, so give it only what `deploy` needs, for one app's environment. Never attach `iam:*`, `amplifygen3:*` or a managed policy such as `PowerUserAccess`; the one exception is `AmplifyBackendDeployFullAccess`, for a Gen 2 backend's `ampx pipeline-deploy` ([gen2.md](gen2.md#with-gen-3-hosting)). The backend deploys through the CDK execution role, which has `AdministratorAccess` by default ([gen2-hosting.md](gen2-hosting.md)), so a role with that policy can, in effect, create any resource: keep its trust policy to one branch or environment. Fill in the Region, account, app and environment:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "amplifygen3:CreateSourceUpload", "Resource": "*" },
    { "Effect": "Allow", "Action": "amplifygen3:GetApp",
      "Resource": "arn:aws:amplifygen3:us-east-2:123456789012:app/my-app" },
    { "Effect": "Allow",
      "Action": ["amplifygen3:CreateDeployment", "amplifygen3:GetDeployment", "amplifygen3:ListAliases", "amplifygen3:GetAlias"],
      "Resource": ["arn:aws:amplifygen3:us-east-2:123456789012:app/my-app/environment/production",
                   "arn:aws:amplifygen3:us-east-2:123456789012:app/my-app/environment/production/*"] }
  ]
}
```

- **Tested** with the AWS CLI 2.43.1, on an app without a backend: with only this policy, `deploy -e production` succeeded from source and with `--prebuilt`, and `deploy -e preview` uploaded the files, then failed with `not authorized to perform: amplifygen3:CreateDeployment on resource: arn:aws:amplifygen3:<region>:<account>:app/<app>/environment/preview` (exit `250`); no deployment was created.
- `CreateSourceUpload` takes no resource, so it is on `*`; an upload alone deploys nothing.
- Create the app first, with a person's credentials (`aws amplifygen3 create`): this role cannot create one.
- One role per environment keeps a `preview` job from deploying `production`.
