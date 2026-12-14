# Reading Audit Records

DSQL writes records to S3 as gzip-compressed files with one JSON record per line. The default
key is
`AWSLogs/<account-id>/dsql/<region>/yyyy/MM/dd/HH/<account-id>_dsql_audit_logs_<region>_<yyyyMMddTHHZ>_<id>.log.gz`.
The date and hour come from `event_timestamp` in UTC, and one hour can span several files.
If the user customized the path, ask for the prefix.

## Fetch and Filter

The filters below need `jq`. Run `mktemp -d` once and use the absolute path it prints as
`<dir>` in every command below, because each command can run in a new shell. Keep the records
out of the user's working directory. Download one hour of records, then filter by cluster:

```bash
aws s3 cp s3://<bucket>/AWSLogs/<account-id>/dsql/<region>/2026/11/04/18/ <dir>/raw/ --recursive
find <dir>/raw -name '*.log.gz' -exec gunzip -c {} + | jq -c 'select((.resource_arn // "") | endswith("/<cluster-id>"))' > <dir>/records.jsonl
```

In a multi-Region cluster, each Region's cluster has its own ID. Filter each Region's records
by the ID of that Region's cluster, from `multiRegionProperties.clusters`.

A delivery created with `--record-fields` writes only those fields, and a `select` on a missing
field returns nothing without an error. Before you trust an empty result, list the fields the
records contain: `find <dir>/raw -name '*.log.gz' -exec gunzip -c {} + | jq -c -n '[inputs | keys[]] | unique'`. The cluster filter needs
`resource_arn`. The session, transaction, and deduplication steps below need `session_id`,
`transaction_id`, and `statement_id`.

Common questions. Save the fields to report once as a `jq` function, then reuse it. Add
`statement_text` only when the question needs it:

```bash
cat > <dir>/report.jq <<'EOF'
def report: {t: (.event_timestamp / 1000 | floor | todate), iam_arn, session_user, client_application, session_id, transaction_id, class, command, object_name};
EOF
# Schema and permission changes
jq -c 'include "report" {search: "<dir>"}; select(.class == "DDL" or .class == "ROLE") | report' <dir>/records.jsonl
# Who dropped a table
jq -c 'include "report" {search: "<dir>"}; select(.command == "DROP TABLE" and .object_name == "public.orders") | report' <dir>/records.jsonl
# Everything one IAM identity ran
jq -c 'include "report" {search: "<dir>"}; select(.iam_arn == "arn:aws:iam::<account-id>:role/<Role>") | report' <dir>/records.jsonl
# Changes to audit settings (DSQL always audits these), including every ALTER SYSTEM. Skips reads such as SHOW
jq -c 'include "report" {search: "<dir>"}; select(.command == "ALTER SYSTEM" or ((.command == "ALTER ROLE" or .command == "SET" or .command == "RESET") and ((.statement_text // "") | test("dsql_audit|reset\\s+all"; "i"))) or ((.statement_text // "") | test("(set|reset)_audit_config"; "i"))) | report + {statement_text}' <dir>/records.jsonl
# The rest of one session
jq -c 'include "report" {search: "<dir>"}; select(.session_id == "<session-id>") | report' <dir>/records.jsonl
```

- **Audit setting functions:** Each `sys.set_audit_config` or `sys.reset_audit_config` call
  produces a `FUNCTION` record and a `ROLE` record. The `ROLE` record's `statement_text` is the
  `ALTER ROLE` statement DSQL ran, which names the role that was actually changed.

- **Order:** Records can arrive out of order. Sort with
  `jq -s 'sort_by(.event_timestamp, .session_id, .transaction_id, .statement_id, .substatement_id)[]'`.
- **Count statements, not records:** One statement can produce several records, such as the
  `TABLE` and `INDEX` records of a `CREATE TABLE` with a primary key. Records with the same
  `transaction_id` and `statement_id` come from the same statement, so deduplicate on
  `[.transaction_id, .statement_id]`.
- **Tables in reads and writes:** `READ` and `WRITE` records have no `object_name`. Match the
  table in `statement_text`, and tell the user that the match is textual. Use
  `(.statement_text // "")` before `test`, because `test` stops `jq` with an error on a record
  that has no `statement_text`.
- **Sensitive values:** Project only the fields the question needs. Print `statement_text` or
  `parameters` only when the user asks, because they can contain literal values. Delete
  `<dir>` when the investigation ends.

## Investigating Activity

1. Report each finding with these fields: `event_timestamp` (as UTC), `iam_arn`,
   `session_user`, `client_application`, `session_id`, `command`, and `object_name`.
2. Pivot on `session_id` or `transaction_id` to see related statements.
3. **A record shows that a statement ran, not that it committed.** DSQL also records the
   statements of rolled-back transactions, and records have no success or rollback field.
   Before you name who dropped or changed an object, check that the change is still in effect,
   for example `SELECT to_regclass('public.orders');` returns `NULL` after a committed drop. If
   the role's settings included the `misc` class, a `ROLLBACK` record with the same
   `transaction_id` shows that the transaction rolled back.
4. For the connection itself (source IP, authentication), join CloudTrail `DbConnect` /
   `DbConnectAdmin` events on their `requestID`, which equals the record's `session_id`, if the
   trail records data events.
5. **MUST NOT** conclude that something didn't happen because no record exists. Records for one
   hour arrive in several files over several minutes, so download the hour again after the
   records have had time to arrive. Then check whether the statement's class was audited for
   that role at that time, whether
   audit-setting changes excluded the role, and whether `AuditLogDeliveryNotConfigured` was
   above `0` during the window. See [troubleshooting.md](troubleshooting.md).
6. In a multi-Region cluster, DSQL records each statement only in the Region where it ran.
   Search the prefix of every Region in the cluster group, and filter each Region by its own
   cluster ID.

## Record Fields

| Field                                               | Meaning                                                                                                                      |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `resource_arn`, `cluster_id`                        | Cluster ARN and ID                                                                                                           |
| `aws_region`                                        | Region of the cluster                                                                                                        |
| `event_timestamp`                                   | Statement start, in milliseconds since the Unix epoch (UTC)                                                                  |
| `schema_version`, `type`                            | Record format version (for example, `1.0`); type is always `SESSION`                                                         |
| `database`                                          | Database name, such as `postgres`                                                                                            |
| `session_id`                                        | Connection ID                                                                                                                |
| `iam_principal`, `iam_arn`                          | Unique ID and ARN of the IAM identity that authenticated the connection                                                      |
| `session_user`                                      | Database role of the connection                                                                                              |
| `user_id`                                           | OID of the role that ran the statement. It differs after `SET LOCAL ROLE` or inside `SECURITY DEFINER`                       |
| `client_application`                                | Client `application_name`                                                                                                    |
| `transaction_id`, `statement_id`, `substatement_id` | Identify the transaction, the statement, and the substatement                                                                |
| `class`                                             | `READ`, `WRITE`, `FUNCTION`, `ROLE`, `DDL`, or `MISC`                                                                        |
| `command`                                           | For example, `SELECT`, `INSERT`, or `CREATE TABLE`                                                                           |
| `object_type`                                       | For example, `TABLE`, `INDEX`, or `FUNCTION`: in `DDL`/`FUNCTION` records, and in `ROLE` records for object `GRANT`/`REVOKE` |
| `object_name`                                       | Qualified name, such as `public.orders`. Only in `DDL` and `FUNCTION` records                                                |
| `statement_text`                                    | Statement as sent, including literals. `<not logged>` if `log_statement` is `off`                                            |
| `parameters`                                        | Comma-separated bound values; `<not logged>`, `<none>`, or `<long param suppressed>`                                         |
| `rows_affected`                                     | Rows read or changed. Only when `dsql_audit.log_rows` is `on`                                                                |

Records omit fields that don't apply. A delivery created with `--record-fields` contains only
those fields.
