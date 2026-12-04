# Audit Settings

Audit settings choose which statements DSQL records. Only `admin` and members of
`pg_dsql_audit_admin` can change them, and only while delivery exists in every Region. See
[delivery.md](delivery.md).

## Settings

| Setting                             | Default | Effect                                                                                      |
| ----------------------------------- | ------- | ------------------------------------------------------------------------------------------- |
| `dsql_audit.log`                    | `none`  | Comma-separated classes to audit, or `all` / `none`. Exclude a class with `-`: `all,-misc`. |
| `dsql_audit.log_parameter`          | `off`   | `on` records bound parameter values in `parameters`.                                        |
| `dsql_audit.log_parameter_max_size` | `0`     | Max bytes of a variable-length parameter value (`0` = no limit). Recommend `4096`.          |
| `dsql_audit.log_rows`               | `off`   | `on` records rows read or changed in `rows_affected`.                                       |
| `dsql_audit.log_statement`          | `on`    | `off` replaces `statement_text` and `parameters` with `<not logged>`.                       |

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

To remove the baseline, run `ALTER SYSTEM RESET dsql_audit.log;`. Run each `ALTER SYSTEM`
statement alone through `psql-connect.sh --command`, never through `transact`.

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
- Changes apply to new connections, and can take a few minutes.

## Viewing Settings

- **Effective for a connection:** Connect as the role, then run `SHOW dsql_audit.log;`.
- **Per-role overrides:**

```sql
SELECT r.rolname, s.setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole;
```

## Audit Administration

For separation of duties, give audit administration to a dedicated role, and give database
administrators `pg_dsql_admin`. `pg_dsql_admin` has `admin`'s privileges but can't change audit
settings or grant `pg_dsql_audit_admin`. You can't connect as either built-in role directly.
Connect as `admin` and run:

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

A role with `CREATEROLE` can create roles, and a new role has no audit settings of its own.
Include `role` in the baseline, or in the settings of every `CREATEROLE` role, to record role
creation and IAM mapping. For general role setup, see
[access-control.md](../access-control.md).
