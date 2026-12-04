# Reading Audit Records

DSQL writes records to S3 as gzip-compressed files with one JSON record per line. The default
key is
`AWSLogs/<account-id>/dsql/<region>/yyyy/MM/dd/HH/<account-id>_dsql_audit_logs_<region>_<yyyyMMddTHHZ>_<id>.log.gz`.
The date and hour come from `event_timestamp` in UTC, and one hour can span several files.
If the user customized the path, ask for the prefix.

## Fetch and Filter

The filters below need `jq`. Download one hour of records, then filter by cluster:

```bash
aws s3 cp s3://<bucket>/AWSLogs/<account-id>/dsql/<region>/2026/11/04/18/ ./dsql-audit/ --recursive
gunzip -c ./dsql-audit/*.log.gz | jq -c 'select((.resource_arn // "") | endswith("/<cluster-id>"))' > records.jsonl
```

A delivery created with `--record-fields` writes only those fields, and a `select` on a missing
field returns nothing without an error. Before you trust an empty result, list the fields the
records contain: `gunzip -c ./dsql-audit/*.log.gz | head -1 | jq -c keys`. The cluster filter
needs `resource_arn`. The session, transaction, and deduplication steps below need
`session_id`, `transaction_id`, and `statement_id`.

Common questions:

```bash
# Schema and permission changes
jq -c 'select(.class == "DDL" or .class == "ROLE")
  | {t: (.event_timestamp / 1000 | floor | todate), iam_arn, session_user, command, object_name}' records.jsonl
# Who dropped a table
jq -c 'select(.command == "DROP TABLE" and .object_name == "public.orders")' records.jsonl
# Everything one IAM identity ran
jq -c 'select(.iam_arn == "arn:aws:iam::<account-id>:role/<Role>")' records.jsonl
# Changes to audit settings (DSQL always audits these). Skips reads such as current_setting('dsql_audit.log')
jq -c 'select((.statement_text // "") | test("set_audit_config|reset_audit_config|(alter\\s+(system|role)\\b|\\bset\\s)[^;]*dsql_audit\\."; "i"))' records.jsonl
# The rest of one session
jq -c 'select(.session_id == "<session-id>")' records.jsonl
```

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
  `parameters` only when the user asks, because they can contain literal values.

## Investigating Activity

1. Report each finding with these fields: `event_timestamp` (as UTC), `iam_arn`,
   `session_user`, `client_application`, `session_id`, `command`, and `object_name`.
2. Pivot on `session_id` or `transaction_id` to see related statements.
3. For the connection itself (source IP, authentication), cross-check CloudTrail
   `DbConnect` / `DbConnectAdmin` data events for the same identity and time, if the trail
   records data events.
4. **MUST NOT** conclude that something didn't happen because no record exists. Records for one
   hour arrive in several files over several minutes, so download the hour again after the
   records have had time to arrive. Then check whether the statement's class was audited for
   that role at that time, whether
   audit-setting changes excluded the role, and whether `AuditLogDeliveryNotConfigured` was
   above `0` during the window. See [troubleshooting.md](troubleshooting.md).
5. In a multi-Region cluster, DSQL records each statement only in the Region where it ran.
   Search the prefix of every Region in the cluster group.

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
