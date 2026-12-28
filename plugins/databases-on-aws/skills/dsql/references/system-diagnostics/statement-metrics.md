# DSQL Statement Statistics Metrics Reference

The metrics, labels, aggregation rules, signals, and data caveats that [statement-workflow.md](statement-workflow.md) uses. Query templates are in [statement-promql-patterns.md](statement-promql-patterns.md). Sources: [statement statistics](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/dsql-statement-statistics.html), [CloudWatch metrics](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/cloudwatch-monitoring.html), [billing](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/billing-metering.html), and [Aurora DSQL pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/).

**Contents:** [Evidence Guardrail](#evidence-guardrail) · [Metrics](#metrics) · [Labels](#labels) · [Aggregation Rules](#aggregation-rules) · [DPU Coverage](#dpu-coverage) · [Signals](#signals) · [Data Caveats](#data-caveats)

---

## Evidence Guardrail

Statement statistics tell you _how much_ work a statement did, not _why_. They carry no plan, no scan type, and no index state. Each signal below is a **candidate to confirm in Workflow 9 (`EXPLAIN ANALYZE`)**, never a finding. You **MAY** state what the numbers prove ("this statement runs 1,200 times per second and returns 1 row per call"). You **MUST NOT** state a scan type, a missing index, or a plan change from these metrics, not even as "likely".

## Metrics

A DPU (distributed processing unit) is the unit that Aurora DSQL uses to measure and bill work. **Statement DPU** = compute + read + write + multi-Region write DPU. For one statement it is that statement's DPU; in "% of statement DPU", "share of statement DPU", and coverage it is the sum over all statements.

| Metric                                  | Unit    | Meaning                                                                              |
| --------------------------------------- | ------- | ------------------------------------------------------------------------------------ |
| `aws.dsql.query.calls`                  | Count   | Successful executions (calls)                                                        |
| `aws.dsql.query.time`                   | Seconds | Planning and execution time                                                          |
| `aws.dsql.query.rows`                   | Count   | Rows returned (`SELECT`) or changed (`INSERT`, `UPDATE`, `DELETE`)                   |
| `aws.dsql.query.compute_dpu`            | DPU     | Query-processor work: filter, sort, join, aggregate                                  |
| `aws.dsql.query.read_dpu`               | DPU     | Reading from storage                                                                 |
| `aws.dsql.query.write_dpu`              | DPU     | Writing to storage, including secondary indexes                                      |
| `aws.dsql.query.multi_region_write_dpu` | DPU     | Writes in the peered Region of a multi-Region cluster; 0 for a single-Region cluster |
| `aws.dsql.query.compute.time`           | Seconds | Time in the query processor, without storage requests                                |
| `aws.dsql.query.storage.time`           | Seconds | Time on storage servers during reads                                                 |
| `aws.dsql.query.scanned_rows`           | Count   | Estimated rows that the statement's storage scans visited                            |

## Labels

| Label                           | Purpose                                                                                         |
| ------------------------------- | ----------------------------------------------------------------------------------------------- |
| `@resource.aws.dsql.cluster_id` | Cluster ID. **MUST** be in every selector                                                       |
| `db.query.id`                   | Query ID: groups all runs of one normalized statement. Joins to the SQL text in CloudWatch Logs |
| `application.name`              | Client `application_name`. Absent when the connection sets none.                                |
| `aws.dsql.session.role.arn`     | IAM identity of the connection. Print the role name only                                        |

Aurora DSQL normalizes each statement: it removes comments, replaces each literal with a placeholder (`$0`, `$1`, …), and collapses white space. Statements that differ only in literal values share one text and one query ID. There is one time series per cluster × query ID × IAM identity × application name.

---

## Aggregation Rules

Each data point holds only the work since the previous data point (delta), about once per minute.

| Want              | Formula                                                 |
| ----------------- | ------------------------------------------------------- |
| Total in a window | `sum by (L) (sum_over_time({M, ...}[W]))`               |
| Per call          | total(`X`) ÷ total(calls), same window and same labels  |
| Per second        | total(`X`) ÷ window length in seconds                   |
| Share of cluster  | total(`X`) by statement ÷ `scalar(sum(total(X)))` × 100 |
| Mean latency (ms) | total(time) ÷ total(calls) × 1000                       |

- **MUST NOT** use `rate()`, `increase()`, `irate()`, or `avg_over_time()`. They assume counters or give equal weight to quiet minutes.
- **MUST NOT** read the latest data point as "the current value"; it holds about one minute of work.
- **MUST NOT** average per-minute per-call values. Divide the sums.

## DPU Coverage

**MUST** report DPUs only, never a dollar amount or a price per DPU. For a dollar question, give the DPUs and the share with its coverage, and point to the [Aurora DSQL pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/) page or the AWS bill (Cost Explorer).

Cluster totals are in namespace `AWS/AuroraDSQL`, dimension `ClusterId`, statistic `Sum`: `TotalDPU` = `ComputeDPU` + `ReadDPU` + `WriteDPU` + `MultiRegionWriteDPU` + `StreamDPU` + `AuditDPU` ([template](statement-promql-patterns.md#cluster-dpu-totals)). The components add up to `TotalDPU` within 1%; report a larger difference as "unexplained". Work that statement statistics do not carry: commits, idle sessions, CDC streams (`StreamDPU`), and audit logging (`AuditDPU`); no statement carries `StreamDPU` or `AuditDPU`. Each transaction carries some of this work: when `TotalTransactions` is about equal to calls, give the unattributed DPU per transaction in Workload Profile as a measured fact. Low coverage alone is not a finding: it **MUST NOT** lead the Executive Summary or prompt a search for hidden statements; it becomes a candidate only through [per-call overhead](#per-call-overhead). A fall in coverage with a rise in `TotalDPU` is a change, not low coverage alone: for a DPU-increase question it leads the Executive Summary, with the DPU outside statements and the component that rose.

| Value                      | Formula                                                                                                                                          |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| Coverage per component     | statement compute ÷ `ComputeDPU`; statement read ÷ `ReadDPU`; statement write ÷ `WriteDPU`; statement multi-Region write ÷ `MultiRegionWriteDPU` |
| Total coverage             | statement DPU ÷ `TotalDPU`                                                                                                                       |
| Unattributed share         | 1 − total coverage, split by component (with `StreamDPU` and `AuditDPU` as their own parts) so that the parts add up                             |
| "% of DPU" for a statement | its DPU ÷ the statement DPU of all statements, stated with the total coverage                                                                    |

---

## Signals

Each signal uses sums over one window and needs ≥ 100 calls, unless it says otherwise. Thresholds are defaults; state the values that you used.

### Low volume

- **Formula:** total calls in the window (after any application or IAM identity filter).
- **Threshold:** < 1,000 calls. A few query IDs with many calls is not low volume.
- **What it means:** too little activity for ranks, shares, optimization candidates, or regression claims.
- **Next step:** write the [low-volume report](statement-workflow.md#low-volume-report).

### Top consumer

- **Formula:** share of statement time or statement DPU.
- **Threshold:** ≥ 20%, or rank 1–5.
- **What it means:** the statement does that share of the attributed work. It is not that share of the bill (see [DPU Coverage](#dpu-coverage)).
- **Next step:** find its [cost driver](#cost-driver).

### Cost driver

- **Formula:** DPU per call ÷ cluster statement DPU per call; calls share ÷ DPU share. Against a baseline: calls ratio and DPU-per-call ratio.
- **Threshold:** unit cost when DPU per call ≥ 10× the cluster value; volume when calls share ≥ 2× DPU share; otherwise mixed.
- **What it means:** unit cost = each call is expensive; volume = many cheap calls.
- **Next step:** unit cost → Workflow 9. Volume → application-side options (cache, batch) for the owner.

### Regressed statement

- **Formula:** mean latency or DPU per call, now ÷ baseline.
- **Threshold:** ratio ≥ 1.5 with ≥ 100 calls in both windows and ≥ 0.04% of statement DPU or time (smaller ones are a count only).
- **What it means:** each call costs more than before. A higher share alone is not a regression: the share also rises when the rest of the cluster falls. "Time grew 3×" because calls grew 3× is load growth. If rows per call grew by about the same factor, report it as data growth, not a regression. If scanned rows per call grew and rows per call did not, it is a regression: give both per-call values. If at least half of the compared statements have a ratio ≥ 1.5, report one cluster-wide per-call change (Workflow 12), and flag only statements whose ratio is ≥ 1.5× the median ratio of the compared statements.
- **Next step:** Workflow 9, with the old and new values.

### Calls growth

- **Formula:** calls now ÷ calls in the baseline, next to the cluster calls ratio without this statement and without the regressed statements, for every statement of the Phase 4 pool with ≥ 100 calls in the window and any calls in the baseline.
- **Threshold:** ≥ 1.5 with ≥ 1% of current time or DPU.
- **What it means:** the statement runs more often. More than 1.2× that cluster ratio = it started running more; 0.8–1.2× = load growth; less than 0.8× = it grew less than the rest of the cluster: not calls growth, a count only.
- **Next step:** ask the owner what calls it more often.

### Chatty / N+1

- **Formula:** calls per second, rows per call, and mean latency, by query ID.
- **Threshold:** ≥ 10 calls per second, ≤ 1 row per call, and ≤ 5 ms mean. For bursty traffic, also use the peak 15-minute rate.
- **Loop shape:** a parent statement (`PARENT`) of the same caller with ≥ 2 rows per call, such that the child's calls are 0.5–1.2× `PARENT`'s returned rows and ≥ 2× `PARENT`'s calls: each row that `PARENT` returns starts at most one child call (fewer when the client caches). With more child calls than that, other traffic also runs the child: it is not a loop shape. The match **MUST** hold in at least half of the 5-minute steps in which the child has calls, not only in the window totals. Look for `PARENT` among all statements of the caller ([templates](statement-promql-patterns.md#optimization-signals)).
- **Same caller:** the caller is the application name and IAM role name with the most child calls (generated names without their suffix). Count only the caller's calls and rows, for the child and for each `PARENT`: rows that another application or role reads do not count toward a loop shape.
- **Rate change:** a change step is a 5-minute step in which the child's calls are ≥ 1.3× or ≤ 0.7× the calls of the step before, both steps with calls. The match holds in a change step only when `PARENT`'s rows change with the child's calls: the child calls per parent row are also within ±10% of their value in the step before. Apply the first case that fits:
  1. The window has change steps: the match **MUST** hold in at least half of them; otherwise it is not a loop shape.
  2. No change step, and the caller's application name is not set or is a default name (`psql`, `PostgreSQL JDBC Driver`): it is not a loop shape. Report "a statement with matching row volume exists".
  3. No change step, any other caller: it is a loop shape that no rate change confirmed; say so.
- **Severity:** Rate the candidate only with a loop shape, by the caller's part of the child's share (the share × the caller's fraction of the child's calls), one level lower in case 3. If more than one `PARENT` has a loop shape, name none of them, say that several statements match, and rate the candidate Low. Without a loop shape, rate it Low and say "this is not a loop shape". A single-row `INSERT`, `UPDATE`, or `DELETE` without a parent is also Low.
- **What it means:** with a loop shape, the client may run the child statement once for each row of the parent, for example one lookup for each item of a list. Report it as an N+1 candidate for the owner to confirm: the metrics cannot prove that the two statements are linked. A rate change rules out a parent whose rows stay flat, but two statements that every request runs at a fixed ratio also change together. Without a loop shape, a high rate of single-row statements is the normal shape of per-request OLTP traffic, even at a fixed ratio between statements: say so, title the candidate "High-rate single-row statement", and **MUST NOT** call it N+1 or "likely N+1".
- **No guessed cause:** **MUST NOT** give a likely cause for a call ratio between statements (for example the same row fetched again in each request): the metrics cannot show why. Give the ratio as a measured fact for the owner to explain.
- **Next step:** options for the owner: `WHERE id = ANY($1)`, multi-row `INSERT`, joins, or caching. Each call has fixed overhead; fewer, larger calls reduce that overhead.

### Read-heavy per returned row

- **Formula:** scanned rows ÷ rows.
- **Threshold:** ≥ 100 with rows > 0, and ≥ 1% of statement DPU or time.
- **What it means:** storage visits many rows for each row that the statement returns or changes. For an aggregate (`GROUP BY`, `count(`, `sum(`, `max(` …) a high ratio can be correct; lower its severity by one level.
- **Next step:** Workflow 9 to see the access path. For a `count(*)` that returns 1 row per call, also ask the owner whether the code needs the exact count or only whether a row exists: `EXISTS (…)` or `SELECT 1 … LIMIT 1` can stop at the first matching row.

### Read-heavy with few rows

- **Formula:** rows per call, and read DPU per call ÷ the median of statements with ≥ 100 calls.
- **Threshold:** < 0.5 rows per call, ≥ 10× the median, and ≥ 1% of statement read DPU.
- **What it means:** the statement reads a lot and returns fewer than 0.5 rows per call, for example lookups that miss, or an `UPDATE` whose `WHERE` matches nothing.
- **Next step:** Workflow 9.

### Rows-heavy

- **Formula:** rows per call, and share of cluster rows.
- **Threshold:** ≥ 1,000 rows per call, or ≥ 50% of cluster rows with ≥ 100 rows per call. List `SELECT` and DML apart.
- **What it means:** a `SELECT` without `LIMIT`, client-side filtering, or large batch DML.
- **Next step:** options for the owner: `LIMIT`, server-side filters, batches under the 3,000-row transaction limit.

### High per-call latency

- **Formula:** mean latency; storage time ÷ time.
- **Threshold:** ≥ 100 ms mean. Storage time ÷ time ≥ 0.7 means that the time goes to storage reads.
- **What it means:** each call is slow.
- **Next step:** Workflow 9.

### Per-call overhead

- **Formula:** statement compute DPU ÷ cluster `ComputeDPU`.
- **Threshold:** < 60%, with ≥ 10 cluster calls per second. It is a candidate only when single-row `INSERT`, `UPDATE`, or `DELETE` statements have ≥ 50% of the cluster calls; rate it by those statements' combined share of statement DPU. Otherwise give the value in Workload Profile as a measured fact, with no severity.
- **What it means:** much compute goes outside statement execution, for example to commits of many small transactions. One transaction for each request is normal for OLTP traffic. It is a cost item when the workload is mostly a stream of single-row writes that the client can batch; the owner decides whether batching fits.
- **Next step:** options: batch statements; use fewer, larger transactions. Not a Workflow 9 item.

---

## Data Caveats

Add each caveat that affects a report to its Data Caveats section.

- **Only successful top-level `SELECT`, `INSERT`, `UPDATE`, `DELETE` are counted:** No error counts. `BEGIN`, `COMMIT` (commit latency is the cluster metric `CommitLatency`), `SET`, and DDL are absent. Statements of a transaction that fails at commit still count, and a retried transaction counts its statements again.
- **No minimum, maximum, or percentiles:** Report means only; **MUST NOT** claim tail latency.
- **No waits or cluster-level load:** Use Workflow 12 (AAS wait events).
- **`scanned_rows` is an estimate:** Use scanned rows per returned row only for ratios of 10× or more. A regression is decided by mean latency or DPU per call (≥ 1.5×); scanned rows per call next to it only shows whether rows per call drove the change.
- **Coverage per component changed vs the baseline:** Give both values and the component; **MUST NOT** assign the unattributed part to any statement.
- **Query-ID churn: re-created tables, per-run or per-tenant names:** Group by shape: the text with generated names replaced by `<ID>`, and one example ID per shape.
- **IN-list families: one query ID per `IN (...)` list length:** Find them in the SQL text: replace each `IN ($n, …)` list with `IN (…)` and group the IDs with the same result. Report each family as one line; families raise the new and gone counts.
- **Generated application names (`run-1a2b3c4d`, one per host or deploy):** Group by the name without the generated suffix ([template](statement-promql-patterns.md#dpu-by-application-and-iam-identity)), and say so.
- **Default application names (`psql`, `PostgreSQL JDBC Driver`) or no name:** Attribution by application is limited; report "(application name not set)" for no name.
- **SQL text missing for some IDs:** Pool them in one "text not available" (no text) or "text not retrieved" (the call failed) row per window; **MUST NOT** count it as new or gone, or classify it by statement type.
- **SQL text is cut at 32 KiB:** Classify a cut text only when its `FROM` is visible.
- **Statement statistics on for only part of a window:** Shrink the window to the covered hours, or mark the baseline "partial" ([Phase 0](statement-workflow.md#phase-0-discovery-and-volume)).
- **Bursty traffic (fewer than 80% of 5-minute steps have calls):** Give the peak 15-minute rate next to the window average.
- **Short windows can shift work by a minute or more:** Use windows of 15 minutes or more.
- **Small differences between runs:** Do not report differences under 1% as change.
