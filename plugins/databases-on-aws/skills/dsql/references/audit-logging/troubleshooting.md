# Audit Logging Troubleshooting

## Records Don't Arrive

Records normally appear within several minutes. Check in this order, and stop at the first
failure:

1. **Delivery source:** `SELECT * FROM sys.audit_delivery_status();`. Every Region MUST show
   `has_delivery = t`. If a Region shows `f`, set up delivery there. See
   [delivery.md](delivery.md).
2. **Delivery:** `aws logs describe-deliveries --region <region>`, in every Region. A delivery
   MUST connect the cluster's delivery source to the bucket's delivery destination. If the
   cluster has a delivery source but no delivery, DSQL drops the records. In that state
   `has_delivery` shows `t`, `AuditLogDeliveryNotConfigured` stays at `0`, and
   `AuditLogRecordsGenerated` can be above `0`. Create the delivery (see
   [delivery.md](delivery.md)). Records generated before the delivery exists aren't delivered
   later.
3. **Settings:** Connect **as the role being audited** and run `SHOW dsql_audit.log;`. If the
   result is `none`, that role isn't audited. Remember that changes reach only new
   connections. See [settings.md](settings.md).
4. **Metrics:** If `AuditLogDeliveryNotConfigured` is above `0`, the cluster has no delivery
   source. If `AuditLogRecordsGenerated` is above `0` but no objects arrive in the bucket, the
   delivery exists (step 2), so continue to step 5.
5. **Policies and keys:**
   - The bucket exists, and its policy still lets CloudWatch Logs write to it.
   - The cluster's customer managed key includes both audit statements. See
     [delivery.md](delivery.md#customer-managed-keys).
   - If the bucket uses SSE-KMS, its key allows log delivery.
   - Both keys are enabled.

Expected cases that aren't failures:

- Statements that fail before they run (for example, syntax errors) produce no record.
- Statements that touch only `pg_catalog` produce no record.
- A restored cluster produces no records until you set up delivery for it.

## Placeholder Values

| Value                     | Field            | Cause                                                             |
| ------------------------- | ---------------- | ----------------------------------------------------------------- |
| `<not logged>`            | `statement_text` | `dsql_audit.log_statement` is `off`                               |
| `<not logged>`            | `parameters`     | `dsql_audit.log_parameter` or `dsql_audit.log_statement` is `off` |
| `<none>`                  | `parameters`     | The statement has no bound parameters                             |
| `<long param suppressed>` | `parameters`     | The value is longer than `dsql_audit.log_parameter_max_size`      |

## Error Messages

| Error                                                                                             | Cause                                                                                                                                                       | Fix                                                                                                              |
| ------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `cannot change audit configuration parameter "..." while a region has no audit delivery`          | A cluster in the group has no delivery source (`DETAIL` lists the Regions). Typical after a restore, after someone deleted the source, or right after setup | Set up delivery in each listed Region, wait until `sys.audit_delivery_status()` shows `t` everywhere, then retry |
| `cannot change audit configuration parameter "..." while the cluster group's regions are unknown` | The multi-Region setup is unfinished                                                                                                                        | Finish peering, wait until every cluster is `ACTIVE`, then retry                                                 |
| `permission denied for function set_audit_config`                                                 | The connected role isn't a member of `pg_dsql_audit_admin`                                                                                                  | Connect as `admin` or an audit admin, or have `admin` grant `pg_dsql_audit_admin`                                |
| `permission denied to set parameter "..."`                                                        | The setting name is misspelled or not changeable, or a role that isn't `admin` or an audit admin ran `SET` for an audit setting                             | Use a setting from [settings.md](settings.md#settings) as an audit admin                                         |

## CloudWatch Metrics

DSQL publishes these metrics in the `AWS/AuroraDSQL` namespace with the `ClusterId` dimension.
Use the `Sum` statistic.

| Metric                          | Meaning                                                                           |
| ------------------------------- | --------------------------------------------------------------------------------- |
| `AuditLogRecordsGenerated`      | Audit records generated                                                           |
| `AuditLogRecordsByCategory`     | Records per class (extra `Category` dimension: `READ`, `WRITE`, `DDL`, and so on) |
| `AuditLogMeteredBytes`          | Audit record bytes metered for billing                                            |
| `AuditLogDeliveryNotConfigured` | Transactions with no audit records because delivery isn't set up                  |

Recommend an alarm that fires when the cluster runs without delivery. Show the command and get
confirmation before you create it:

```bash
aws cloudwatch put-metric-alarm --alarm-name dsql-<cluster-id>-audit-delivery-missing \
  --namespace AWS/AuroraDSQL --metric-name AuditLogDeliveryNotConfigured \
  --dimensions Name=ClusterId,Value=<cluster-id> --statistic Sum --period 300 \
  --evaluation-periods 1 --threshold 0 --comparison-operator GreaterThanThreshold \
  --treat-missing-data notBreaching --alarm-actions <sns-topic-arn> --region <region>
```
