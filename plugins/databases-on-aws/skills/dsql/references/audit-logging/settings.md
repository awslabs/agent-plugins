# Audit Settings

Audit settings choose which statements DSQL records. Only `admin` and members of
`pg_dsql_audit_admin` can change them, and only while a delivery source exists in every
Region. See [delivery.md](delivery.md#confirm-delivery).

## Settings

| Setting                             | Default | Effect                                                                                                 |
| ----------------------------------- | ------- | ------------------------------------------------------------------------------------------------------ |
| `dsql_audit.log`                    | `none`  | Comma-separated classes to audit, or `all` / `none`. Exclude a class with `-`: `all,-misc`.            |
| `dsql_audit.log_parameter`          | `off`   | `on` records bound parameter values in `parameters`.                                                   |
| `dsql_audit.log_parameter_max_size` | `0`     | Max bytes of a variable-length parameter value (`0` = no limit). Set `4096` with `log_parameter = on`. |
| `dsql_audit.log_rows`               | `off`   | `on` records rows read or changed in `rows_affected`.                                                  |
| `dsql_audit.log_statement`          | `on`    | `off` replaces `statement_text` and `parameters` with `<not logged>`.                                  |

## Statement Classes

Class names aren't case sensitive.

| Class      | Statements                                                                         |
| ---------- | ---------------------------------------------------------------------------------- |
| `read`     | `SELECT`, and `COPY` from a table or query                                         |
| `write`    | `INSERT`, `UPDATE`, `DELETE`, and `COPY` into a table                              |
| `function` | Function calls                                                                     |
| `role`     | `GRANT`, `REVOKE`, `CREATE`/`ALTER`/`DROP ROLE`, `AWS IAM GRANT`, `AWS IAM REVOKE` |
| `ddl`      | All DDL that isn't in `role`                                                       |
| `misc`     | Statements in no other class, such as `SET`. Includes `misc_set`.                  |
| `misc_set` | `SET` statements                                                                   |

- **Default recommendation:** `ddl,role,write`, which covers statements that change data or
  permissions. `read` and `all` can multiply record volume and cost. See the Safety Rules in
  [workflow.md](workflow.md#safety-rules).
- DSQL doesn't audit statements that fail before they run (for example, syntax errors) or
  statements that access only `pg_catalog`.

## Cluster-Wide Baseline

The baseline applies to every role without its own value, including roles created later.
Prefer it to per-role settings, so new roles are never left unaudited.

```sql
ALTER SYSTEM SET dsql_audit.log = 'ddl,role,write';
```

To remove the baseline, run `ALTER SYSTEM RESET dsql_audit.log;`. Run `ALTER SYSTEM` as
[workflow.md](workflow.md#executing-audit-sql) describes.

## Per-Role Settings

```sql
SELECT sys.set_audit_config('app_user', 'dsql_audit.log', 'ddl,role,write');
SELECT sys.set_audit_config('app_user', 'dsql_audit.log_rows', 'on');
SELECT sys.reset_audit_config('app_user', 'dsql_audit.log');
```

- `sys.reset_audit_config` returns the role to the baseline, or to the default if there's no
  baseline.
- **Exclude a noisy role**, such as a monitor or health check, with
  `sys.set_audit_config('monitor_user', 'dsql_audit.log', 'none')`.
- **Exclude only some classes** with a full value, because the role's value replaces the
  baseline: `sys.set_audit_config('reporting_user', 'dsql_audit.log', 'all,-read')`.
- Run one function call per statement. See
  [workflow.md](workflow.md#executing-audit-sql).

## How Settings Apply

- DSQL applies the settings of the role you **connected as**. Changing the current role, for
  example with `SET LOCAL ROLE`, doesn't change which settings apply. The `user_id` field
  still shows the effective role.
- A per-role setting applies only to connections that log in as that role. Members of the role
  don't inherit it, so set it on each login role, or use the baseline.
- **Per-role changes** apply to new connections. Sessions already open keep their settings.
- **Baseline changes** also reach sessions already open: each one gets a one-time `OC002`
  error, then uses the new value.
- Changes can take a few minutes to apply. If `SHOW` still returns the old value, wait and check
  again from a new connection.

## Viewing Settings

- **Effective for a connection:** Connect as the role, then run `SHOW dsql_audit.log;`.
- **Baseline:** Run `SHOW` for each of the five settings as a role with no per-role override in
  the query below, for example `admin`.
- **Per-role overrides:**

```sql
SELECT r.rolname, s.setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole;
```

## Audit Administration

For separation of duties, give audit administration to a dedicated role, and give database
administrators `pg_dsql_admin`. `pg_dsql_admin` can't change audit settings or grant
`pg_dsql_audit_admin`. It also doesn't let a role create roles or use schemas that `admin`
creates, so grant `CREATEROLE` and the schema privileges separately. You can't connect as
either built-in role directly. Connect as `admin` and run:

```sql
CREATE ROLE audit_admin WITH LOGIN;
GRANT pg_dsql_audit_admin TO audit_admin;
AWS IAM GRANT audit_admin TO 'arn:aws:iam::<account-id>:role/<AuditTeamRole>';
CREATE ROLE db_admin WITH LOGIN CREATEROLE;
GRANT pg_dsql_admin TO db_admin;
AWS IAM GRANT db_admin TO 'arn:aws:iam::<account-id>:role/<DbaTeamRole>';
```

Run each statement as a separate call. Then make these IAM changes:

- Allow `dsql:DbConnect` for both IAM roles. In a multi-Region cluster, list the cluster ARN of
  every Region in the policy. Database roles and IAM mappings replicate to all Regions.
- Remove `dsql:DbConnectAdmin` from identities that don't need it, because any identity that
  can connect as `admin` can change audit settings.
- Connect as these roles with `generate-db-connect-auth-token`, not the admin token.
- Keep the AWS-side controls with the audit team as well. Deleting the delivery, changing what
  it records, or changing the cluster's key policy stops or narrows audit logging without an
  SQL error. Don't give the DBA identities `logs:DeleteDelivery`, `logs:DeleteDeliverySource`,
  `logs:UpdateDeliveryConfiguration`, `kms:PutKeyPolicy` on the cluster's key, or write access
  to the audit bucket and its policy. Set up the alerts in
  [troubleshooting.md](troubleshooting.md#monitoring) as well, including the key-policy alert
  for a cluster with a customer managed key.

A role with `CREATEROLE` can create roles, and a new role has no audit settings of its own.
Include `role` in the baseline, or in the settings of every `CREATEROLE` role, to record role
creation and IAM mapping. For general role setup, see
[access-control.md](../access-control.md).
