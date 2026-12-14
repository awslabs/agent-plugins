# Audit Log Delivery

Delivery connects a cluster to an S3 bucket through CloudWatch Logs vended logs. Each delivery
covers **one cluster in one Region**.

## Required Permissions

The caller needs these permissions:

- **DSQL:** `dsql:AllowVendedLogDeliveryForResource`. This is a permission-only action with no
  API call. `AmazonAuroraDSQLFullAccess` and `AmazonAuroraDSQLConsoleFullAccess` include it.
  A cluster resource-based policy MUST NOT deny it.
- **CloudWatch Logs:** `logs:PutDeliverySource`, `logs:PutDeliveryDestination`, and
  `logs:CreateDelivery` to set up delivery, plus `logs:UpdateDeliveryConfiguration` to change
  it. To list and delete, add `logs:DescribeDeliverySources`, `logs:DescribeDeliveries`,
  `logs:DeleteDelivery`, `logs:DeleteDeliverySource`, and `logs:DeleteDeliveryDestination`.
- **KMS:** For a cluster with a customer managed key, `kms:GetKeyPolicy` and
  `kms:PutKeyPolicy` on that key.
- **S3:** `s3:GetBucketPolicy` and `s3:PutBucketPolicy`. CloudWatch Logs uses them to add its
  write statement to the bucket policy. Reading records needs `s3:ListBucket` and
  `s3:GetObject`.

The managed policies don't include the `logs:` or `s3:` permissions.

## Set Up Delivery (CLI)

Run these three commands for each cluster, in that cluster's Region. Source and destination
names are free-form.

```bash
aws logs put-delivery-source --name <cluster-id>-audit \
  --resource-arn arn:aws:dsql:<region>:<account-id>:cluster/<cluster-id> \
  --log-type AUDIT_LOGS --region <region>

aws logs put-delivery-destination --name <cluster-id>-audit-s3 --output-format json \
  --delivery-destination-configuration destinationResourceArn=arn:aws:s3:::<bucket> \
  --region <region>

aws logs create-delivery --delivery-source-name <cluster-id>-audit \
  --delivery-destination-arn arn:aws:logs:<region>:<account-id>:delivery-destination:<cluster-id>-audit-s3 \
  --region <region>
```

- **Object path:** The default prefix is
  `AWSLogs/<account-id>/dsql/<region>/yyyy/MM/dd/HH/`. To change it, use
  `--s3-delivery-configuration` on
  `create-delivery` or `update-delivery-configuration`.
- **Subset of fields:** Use `--record-fields` with field names from
  [records.md](records.md#record-fields). For example,
  `resource_arn event_timestamp iam_arn session_user session_id transaction_id statement_id class command object_type object_name`
  records who ran which command, and on which object for `DDL` and `FUNCTION` records. It keeps
  the fields that the filters in [records.md](records.md) use to select the cluster and to group
  records by session and statement.
- The DSQL console can also turn on delivery. Use the CLI to change the object path or the
  record fields.

## Confirm Delivery

```sql
SELECT * FROM sys.audit_delivery_status();
```

The query returns one row for each Region of the cluster group. `has_delivery = t` means the
Region has a delivery source. It doesn't prove that a delivery connects the source to a
bucket: DSQL accepts audit setting changes when only the delivery source exists, drops the
records until a delivery exists, and never delivers the dropped records later. The status can
take a few minutes to update.

So in every Region, also find the cluster's delivery source, then its delivery.
`describe-deliveries` doesn't show which cluster a delivery belongs to, so start from the
source:

```bash
aws logs describe-delivery-sources --region <region> \
  --query "deliverySources[?contains(resourceArns, 'arn:aws:dsql:<region>:<account-id>:cluster/<cluster-id>')].name"
aws logs describe-deliveries --region <region> \
  --query "deliveries[?deliverySourceName=='<source-name>'].[id,deliveryDestinationArn]"
```

Delivery is confirmed when both commands return a result in every Region.

## Multi-Region and Restored Clusters

- **Multi-Region:** All clusters in a cluster group share the same audit settings, and a
  change on one cluster applies to all of them. Delivery is per cluster, so set it up in
  **every** Region. If any Region lacks a delivery source, setting changes fail and the error
  lists the missing Regions. Delivery destinations are regional, so create one in each Region. They
  can all point at the same bucket, and each Region's records land under its own `<region>/`
  prefix. One destination can serve several clusters in its Region.
- **Restored cluster:** It inherits the backup's audit settings but not its delivery. Until
  you set up delivery, the cluster produces no records and `AuditLogDeliveryNotConfigured`
  counts the affected transactions.

## Customer Managed Keys

If `encryptionDetails.encryptionType` is `CUSTOMER_MANAGED_KMS_KEY`, the **cluster's** key
policy (`encryptionDetails.kmsKeyArn`) needs both statements below. Without them DSQL drops the
records instead of delivering them in plaintext. DSQL encrypts `statement_text` and
`parameters` with this key, and CloudWatch Logs decrypts them on delivery.

In a multi-Region cluster, each cluster can have its own key. Run `get-cluster` in every Region
and update each cluster's key, with that Region in `SourceArn`. `put-key-policy` replaces the
whole policy, so for each key:

1. Run `mktemp -d` and use the absolute path it prints as `<dir>`. Read the current policy into it:
   `aws kms get-key-policy --key-id <key-arn> --policy-name default --region <region> --query Policy --output text > <dir>/key-policy.json`.
2. Add both statements to its `Statement` array and keep every existing statement. Skip a
   statement whose `Sid` is already there.
3. Show the full merged policy to the user and get confirmation.
4. Write it: `aws kms put-key-policy --key-id <key-arn> --policy-name default --policy file://<dir>/key-policy.json --region <region>`.
5. Confirm that records keep arriving (see [records.md](records.md)), then delete `<dir>`.

```json
[
  {
    "Sid": "AllowAuroraDsqlToProtectAuditLogFields",
    "Effect": "Allow",
    "Principal": { "Service": "dsql.amazonaws.com" },
    "Action": "kms:GenerateDataKey",
    "Resource": "*",
    "Condition": {
      "ArnLike": { "kms:EncryptionContext:SourceArn": "arn:aws:logs:<region>:<account-id>:*" }
    }
  },
  {
    "Sid": "AllowLogDeliveryToReadAuditLogFields",
    "Effect": "Allow",
    "Principal": { "Service": "delivery.logs.amazonaws.com" },
    "Action": ["kms:Decrypt", "kms:GenerateDataKey"],
    "Resource": "*",
    "Condition": {
      "ArnLike": { "kms:EncryptionContext:SourceArn": "arn:aws:logs:<region>:<account-id>:*" }
    }
  }
]
```

This key is separate from the bucket's key. If the bucket uses SSE-KMS, the bucket key's policy
must also allow log delivery.

## Turning Off

**MUST** get explicit confirmation before each step. See the Safety Rules in
[workflow.md](workflow.md#safety-rules).

1. **Reset settings first, once.** The cluster group shares one set of settings, so run the
   resets from any one Region. DSQL accepts setting changes only while every Region has a
   delivery source. After you delete the source in any Region, DSQL rejects the resets (see
   step 3).
   Other people may have made some of the settings, so let the user decide what to reset:
   - List the per-role settings with the `pg_db_role_setting` query in
     [settings.md](settings.md#viewing-settings), and show every `dsql_audit.*` entry to the
     user. **MUST NOT** reset a setting you didn't make unless the user confirms it. Run
     `sys.reset_audit_config('<role>', '<setting>')` only for the entries the user confirms.
   - Ask whether to remove the cluster-wide baseline. If the user confirms, run
     `ALTER SYSTEM RESET` for each of the five settings in
     [settings.md](settings.md#settings), by name. `ALTER SYSTEM RESET dsql_audit.log`
     succeeds when no baseline is set.
   - **MUST NOT** run `ALTER SYSTEM RESET ALL`. It also resets system-level parameters that
     aren't audit settings.
   - Tell the user that settings left in place can't be changed after the delivery source is
     deleted, and that they apply again when someone sets up delivery.
2. **Delete the delivery in every Region** listed in `multiRegionProperties.clusters`, after
   all resets succeed. In each Region:
   - Find the cluster's delivery source and its delivery ID with the commands in
     [Confirm Delivery](#confirm-delivery).
   - Run `aws logs delete-delivery --id <delivery-id> --region <region>` first. CloudWatch Logs
     rejects deleting a source that a delivery still uses.
   - Then run `aws logs delete-delivery-source --name <source> --region <region>`, and, if no
     other delivery uses the destination,
     `aws logs delete-delivery-destination --name <destination> --region <region>`.
3. **If DSQL rejects a reset** because a Region has no delivery source (the error lists the
   Regions), recreate only the delivery source there with `put-delivery-source` (see
   [Set Up Delivery](#set-up-delivery-cli)). Wait until `sys.audit_delivery_status()` shows
   `t` for every Region, run the resets, then delete the source again. This doesn't need a
   delivery.
4. **Keep the records by default.** Delete the audit objects in S3 only if the user asks to.
5. **Remove the monitoring** from [troubleshooting.md](troubleshooting.md#monitoring) after
   step 2. Without a delivery source, `AuditLogDeliveryNotConfigured` counts every
   transaction, so the alarm fires although logging is off. The deletes in step 2 also
   trigger the delivery deletion alert, so tell the user to expect those notifications. In
   every Region of the cluster group:
   - Delete the cluster's alarm:
     `aws cloudwatch delete-alarms --alarm-names dsql-<cluster-id>-audit-delivery-missing --region <region>`.
   - Delete each rule only if nothing else in that Region uses it, and ask the user. The
     delivery deletion rule matches every vended-log delivery in the Region, so keep it if
     `aws logs describe-delivery-sources --region <region>` still lists another cluster's
     `AUDIT_LOGS` source. If the key-policy rule lists other keys, run its `put-rule` again
     without this cluster's key instead.
   - To delete a rule, remove its target first:
     `aws events remove-targets --rule <rule> --ids sns --region <region>`, then
     `aws events delete-rule --name <rule> --region <region>`.

**Deleted cluster:** DSQL stops generating records, but the delivery and delivery source stay
in CloudWatch Logs. Delete them.
