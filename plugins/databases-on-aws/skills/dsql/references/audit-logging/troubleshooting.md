# Audit Logging Troubleshooting

## Records Don't Arrive

Records normally appear within several minutes. Check in this order, and stop at the first
failure:

1. **Delivery:** Run the checks in [delivery.md](delivery.md#confirm-delivery) in every Region.
   If a Region has no delivery source, or a source but no delivery, set up what's missing.
   With a source but no delivery, DSQL drops the records: `has_delivery` shows `t`,
   `AuditLogDeliveryNotConfigured` stays at `0`, and `AuditLogRecordsGenerated` can be above
   `0`.
2. **Settings:** Connect **as the role being audited** and run `SHOW dsql_audit.log;`. If the
   result is `none`, that role isn't audited. See
   [settings.md](settings.md#how-settings-apply) for which sessions a change reaches.
3. **Metrics:** If `AuditLogDeliveryNotConfigured` is above `0`, the cluster has no delivery
   source. If `AuditLogRecordsGenerated` is above `0` but no objects arrive in the bucket, and
   step 1 found the delivery, continue to step 4.
4. **Policies and keys:**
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
| `AuditLogDeliveryNotConfigured` | Transactions with no audit records because the cluster has no delivery source     |

`AuditLogDeliveryNotConfigured` counts only a missing delivery source. It stays at `0` when the
source exists but the delivery doesn't, even though DSQL drops the records.

## Monitoring

Recommend the alarm and the delivery deletion alert for the cluster in every Region of the
group, and the key-policy alert for a cluster with a customer managed key. Show the commands
and get confirmation before you create them. All of them send to an SNS topic in the same Region
as the alarm or rule, with a confirmed subscription. The topic's access policy must allow
`events.amazonaws.com` to publish, with no `aws:SourceArn` or `aws:SourceAccount` condition,
because EventBridge doesn't send them. If the topic is encrypted, use a customer managed key, not
`alias/aws/sns`, and let both `cloudwatch.amazonaws.com` and `events.amazonaws.com` use it
(`kms:Decrypt`, `kms:GenerateDataKey*`). If you reuse the topic from
[cost-alerts.md](../cost-alerts.md#create-the-alarm), add these alarms and rules to its key and
access policies.

**Alarm on a missing delivery source.** Create one per cluster, in that cluster's Region, with
that cluster's ID. It doesn't fire when only the delivery is deleted.

```bash
aws cloudwatch put-metric-alarm --alarm-name dsql-<cluster-id>-audit-delivery-missing \
  --namespace AWS/AuroraDSQL --metric-name AuditLogDeliveryNotConfigured \
  --dimensions Name=ClusterId,Value=<cluster-id> --statistic Sum --period 300 \
  --evaluation-periods 1 --threshold 0 --comparison-operator GreaterThanThreshold \
  --treat-missing-data notBreaching --alarm-actions <sns-topic-arn> --region <region>
```

**Alert when a delivery or delivery source is deleted.** An EventBridge rule on the CloudTrail
events catches the deleted delivery that the alarm misses. It needs a CloudTrail trail with
logging turned on. EventBridge receives the events only in the Region of the call, so create
the rule in every Region. It matches these calls for every vended-log delivery in the Region,
not only audit logs.

```bash
aws events put-rule --name dsql-audit-delivery-deleted --region <region> \
  --event-pattern '{"source":["aws.logs"],"detail-type":["AWS API Call via CloudTrail"],"detail":{"eventSource":["logs.amazonaws.com"],"eventName":["DeleteDelivery","DeleteDeliverySource"]}}'
aws events put-targets --rule dsql-audit-delivery-deleted --region <region> \
  --targets Id=sns,Arn=<sns-topic-arn>
```

**Alert when the cluster's key policy changes.** A key policy without the audit statements
stops delivery without an SQL error. See [delivery.md](delivery.md#customer-managed-keys). For
a cluster with a customer managed key, create this rule in the cluster's Region. It needs the
same trail. List the key ARN (`encryptionDetails.kmsKeyArn`) of every cluster in the Region
that uses one.

```bash
aws events put-rule --name dsql-audit-key-policy-changed --region <region> \
  --event-pattern '{"source":["aws.kms"],"detail-type":["AWS API Call via CloudTrail"],"detail":{"eventSource":["kms.amazonaws.com"],"eventName":["PutKeyPolicy"],"resources":{"ARN":["<key-arn>"]}}}'
aws events put-targets --rule dsql-audit-key-policy-changed --region <region> \
  --targets Id=sns,Arn=<sns-topic-arn>
```
