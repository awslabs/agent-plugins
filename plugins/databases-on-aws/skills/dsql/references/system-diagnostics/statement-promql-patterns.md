# Statement Statistics Query Templates

PromQL, `get_metric_data`, and Logs Insights templates for [statement-workflow.md](statement-workflow.md) (Workflow 14). The metrics and labels are in [statement-metrics.md](statement-metrics.md). Sources: [statement statistics](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/dsql-statement-statistics.html), [CloudWatch metrics](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/cloudwatch-monitoring.html), [Aurora DSQL pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/), and the [CloudWatch PromQL limits](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-PromQL.html).

**Contents:** [Placeholders and Rules](#placeholders-and-rules) · [Discovery](#discovery) · [Baselines](#baselines) · [Top Statements](#top-statements) · [DPU by Application and IAM Identity](#dpu-by-application-and-iam-identity) · [Cluster DPU Totals](#cluster-dpu-totals) · [Statement Lists](#statement-lists) · [Optimization Signals](#optimization-signals) · [Trends](#trends) · [SQL Text](#sql-text)

---

## Placeholders and Rules

**Placeholders:**

- `CLUSTER_ID`: the cluster ID. Statement statistics use the label `@resource.aws.dsql.cluster_id`.
- `WINDOW_START` / `WINDOW_END` and every other `*_START`, `*_END`, `*_UTC`, `*_MINUS_3H`, and `CURRENT_TIME` token: RFC 3339 UTC timestamps that you compute first. `SPAN_START`: the start of a range query (the earliest baseline start in Discovery; 00:00 UTC of the change day in Trends). `TODAY_0000_UTC`: 00:00 UTC today. `BLOCK_START` / `BLOCK_END`: the 6-hour block from Phase 6. `*_MINUS_3H`: that start minus 3 hours. `REGION`: the cluster's Region.
- `END_CEIL`: for a range query, the first multiple of `step` (in Unix seconds) at or after the end of the span (`WINDOW_END`, or the baseline end for a baseline). A point at time `t` covers `t − step` to `t`, and points fall on multiples of `step`. Drop every point with `t ≤` the span start, and the points with `t − step ≥` the span end. If the span start is not a multiple of `step`, the first point kept also covers time before the span: mark it "partial" and leave it out of comparisons. If `END_CEIL` is after the span end, the last point is partial: mark it "partial" and leave it out of comparisons.
- `[24h]` and `86400`: the window length `W` (≤ `24h`) and its length in seconds, except in the daily totals of [Trends](#trends), where `[24h]` is one day.
- `QID1|QID2`: a list of query IDs. `APP` and `ROLE_NAME`: an `application.name` value and an IAM role name. `CHILD`: the query ID of the chatty statement; `PARENT1|PARENT2`: the possible parents from loop-shape step 2; `ROWS_LOW` / `ROWS_HIGH` and `CALLS_HIGH`: see [Optimization Signals](#optimization-signals). For connections that set no application name, use `"application.name"=""`. In a label value, escape `\` and `"`; in a `=~` matcher, also escape regex characters such as `.` and `+` (write `\\.` inside the single-quoted query).

**Rules:**

- For a fixed window, use an instant query with `[W]` and `time="WINDOW_END"`. **MUST NOT** use a range query with `start` = `end`: range points align down to multiples of `step`, so the window shifts.
- For a range query, **MUST** set `end="END_CEIL"`. With `end="WINDOW_END"`, the last, partial step is lost, and a query over the last hours can return no series. Example: at 14:37 UTC with a 1-hour step, `WINDOW_END` is 14:30 and `END_CEIL` is 15:00; the 15:00 point is partial.
- Each label-matcher value **MUST** stay under 5,000 characters, and the whole query under 12,000: put at most 300 query IDs in one `"db.query.id"=~"..."` regex, and repeat a long regex in at most two selectors.
- A range query **MUST** span at most 30 days (the MCP tool description says 7 days; 30 days works), and a range selector at most `[24h]`.
- `topk` results come back unordered: sort each result by value before you rank or number it.
- Pass `region="REGION"` on every call, also to the Logs Insights tools.
- For Logs Insights `start_time` and `end_time`, **MUST** use an explicit `+00:00` offset, for example `2026-12-10T00:00:00+00:00`, not `Z` and not without an offset. On Python 3.10, the Logs tools reject `Z` (`Invalid isoformat string`).
- To limit the analysis to one application or IAM identity, add its label matcher (for example `"aws.dsql.session.role.arn"=~".*/ROLE_NAME"`) to every selector.
- Quote metric and label names that contain `.` or `@`, and use one metric name per selector. A `__name__=~"..."` selector returns an error.

## Discovery

```promql
# Metric names on the cluster (MUST pass start and end)
get_promql_label_values(label_name="__name__", match=["{\"@resource.aws.dsql.cluster_id\"=\"CLUSTER_ID\"}"], start="WINDOW_START", end="WINDOW_END", region="REGION")

# Total calls, and the number of statements (run the first one once per metric for the workload profile)
execute_promql_query(query='sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h]))', time="WINDOW_END", region="REGION")
execute_promql_query(query='count(sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])))', time="WINDOW_END", region="REGION")

# Active hours: the first and last hour with calls, from the earliest baseline start to the window end
execute_promql_range_query(query='sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[1h]))', start="SPAN_START", end="END_CEIL", step="3600s", region="REGION")
```

To list applications or IAM identities, use `label_name="application.name"` or `"aws.dsql.session.role.arn"` with `match=["{\"aws.dsql.query.calls\", \"@resource.aws.dsql.cluster_id\"=\"CLUSTER_ID\"}"]`, and `start="WINDOW_START"`, `end="WINDOW_END"` (without them, the list is empty). Print role names only.

## Baselines

Add `offset 1d` or `offset 7d` after the range. For the adjacent window, use `offset W` (for example `offset 3h`). Query IDs in both windows (an empty result means 0 overlap):

```promql
execute_promql_query(query='count(sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) and sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h] offset 1d)))', time="WINDOW_END", region="REGION")

# Today's hourly mean latency (ms), for an adjacent-window baseline
execute_promql_range_query(query='sum(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[1h])) / sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[1h])) * 1000', start="TODAY_0000_UTC", end="END_CEIL", step="3600s", region="REGION")
```

## Top Statements

```promql
# Top 10 by total time (seconds); use aws.dsql.query.calls or .rows to rank by calls or rows
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])))', time="WINDOW_END", region="REGION")

# Top 10 by mean latency (ms), statements with >= 100 calls
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) >= 100) * 1000)', time="WINDOW_END", region="REGION")

# Top 10 by statement DPU; "+" keeps only statements that have every series, so each term falls back to 0
execute_promql_query(query='topk(10, (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.compute_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) or sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) * 0) + (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.read_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) or sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) * 0) + (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.write_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) or sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) * 0) + (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.multi_region_write_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) or sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) * 0))', time="WINDOW_END", region="REGION")
```

Over 500 statements, page by the first character of the query ID (for example `"db.query.id"=~"[a-m].*"` and `"db.query.id"!~"[a-m].*"`; split a page again if it returns 500 series), and check that the pages add up to the statement count.

## DPU by Application and IAM Identity

Replace `"db.query.id"` with `"application.name"` or `"aws.dsql.session.role.arn"` in the statement DPU template. For generated application names, group by the name without the hex suffix; the first `label_replace` keeps every other name. The example sums calls; put the DPU sum in its place for cost. For IAM identities, **MUST** group by the role name with the second template, so that no account ID reaches the output.

```promql
execute_promql_query(query='sum by ("app")(label_replace(label_replace(sum by ("application.name")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])), "app", "$1", "application.name", "(.*)"), "app", "$1$2", "application.name", "(.+?)-[0-9a-f]{8,}(-[a-z]+)?"))', time="WINDOW_END", region="REGION")
execute_promql_query(query='sum by ("role")(label_replace(sum by ("aws.dsql.session.role.arn")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])), "role", "$1", "aws.dsql.session.role.arn", ".*/(.+)"))', time="WINDOW_END", region="REGION")
```

For the Application column of the [Workflow 9 handoff](statement-workflow.md#presenting-results), get the calls of each handoff statement by application:

```promql
execute_promql_query(query='sum by ("db.query.id", "app")(label_replace(label_replace(sum by ("db.query.id", "application.name")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"=~"QID1|QID2"}[24h])), "app", "$1", "application.name", "(.*)"), "app", "$1$2", "application.name", "(.+?)-[0-9a-f]{8,}(-[a-z]+)?"))', time="WINDOW_END", region="REGION")
```

## Cluster DPU Totals

Standard CloudWatch metrics, namespace `AWS/AuroraDSQL`, dimension `ClusterId`, statistic `Sum`. `start_time` / `end_time` **MUST** be exactly the window (for a baseline, the window moved by the offset). Set `target_datapoints` = window seconds ÷ 300 (`288` for 24 hours) so that the period divides the window, and sum every returned point. Repeat for `ComputeDPU`, `ReadDPU`, `WriteDPU`, `MultiRegionWriteDPU`, `StreamDPU`, and `AuditDPU`; no points means 0. Also get `TotalTransactions` (`Sum`); for a bill question, `ClusterStorageSize` (`Average`, `target_datapoints=1`; do not sum it; it is in bytes: divide by 1,073,741,824 and report GiB in Workload Profile, apart from DPUs); and, for OCC or commit questions, `OccConflicts` (`Sum`) and `CommitLatency` (`Average`, `target_datapoints=1`; do not sum it; it is a P50 metric, so report "average of the median commit latency").

```
get_metric_data(namespace="AWS/AuroraDSQL", metric_name="TotalDPU", dimensions=[{name:"ClusterId", value:"CLUSTER_ID"}], statistic="Sum", start_time="WINDOW_START", end_time="WINDOW_END", target_datapoints=288, region="REGION")
```

## Statement Lists

Get one metric for a list of statements, at most 300 IDs per query; for a baseline, add the offset after `[24h]`. An ID missing from one DPU metric's result has 0 of that component; an ID missing from the calls result did not run in that window (not compared); a failed query is not a missing ID.

```promql
execute_promql_query(query='sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"=~"QID1|QID2"}[24h]))', time="WINDOW_END", region="REGION")

# New statements (swap the two sides for gone statements)
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) unless sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h] offset 7d)))', time="WINDOW_END", region="REGION")
```

## Optimization Signals

For the [loop shape](statement-metrics.md#chatty--n1), step 1 gives the caller: the `app` and `role` with the most child calls (`app` is the name without a generated suffix). Step 1b lists the raw `application.name` values of that caller; build the matcher from them, not from `app`. If every raw value equals `app`, use `"application.name"="APP"`. For generated names, take `PREFIX` and `TAIL` from one raw value: the parts before and after the `-` and hex part (`TAIL` is empty when the name ends with the hex part), and use `"application.name"=~"PREFIX-[0-9a-f]{8,}TAIL"`. If both forms occur, use `"application.name"=~"APP|PREFIX-[0-9a-f]{8,}TAIL"`. When the name is not set, use `"application.name"=""`. Keep this matcher and `"aws.dsql.session.role.arn"=~".*/ROLE_NAME"` in every selector of steps 2–4, in place of `"application.name"="APP"`. `ROWS_LOW` and `ROWS_HIGH` are the caller's child calls in the window ÷ 1.2 and ÷ 0.5; `CALLS_HIGH` is the caller's child calls ÷ 2 (a parent has at most half as many calls as the child). Step 3 gives the child calls per parent row in each 5-minute step: a step with no point does not match, and a `NaN` point is a step with no child calls. Step 4 gives the child's calls in each 5-minute step: the steps with calls are the steps to count. Compare each step with the 5-minute step just before it; a step after a step with no calls is not a change step.

These templates rank one ratio across all statements. For the Phase 5 pool, use [Statement Lists](#statement-lists) instead, and compute the ratios from the sums.

```promql
# Scanned rows per returned row, statements with >= 100 calls
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.scanned_rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) > 0) and on ("db.query.id") (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) >= 100))', time="WINDOW_END", region="REGION")

# Chatty: calls per second of statements with <= 1 row per call (then check mean <= 5 ms)
execute_promql_query(query='topk(10, (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / 86400) and on ("db.query.id") ((sum by ("db.query.id")(sum_over_time({"aws.dsql.query.rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h]))) <= 1))', time="WINDOW_END", region="REGION")

# Loop shape, step 1: the caller of the child (application name without a generated suffix, and IAM role name)
execute_promql_query(query='sum by ("app", "role")(label_replace(label_replace(label_replace(sum by ("application.name", "aws.dsql.session.role.arn")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"="CHILD"}[24h])), "app", "$1", "application.name", "(.*)"), "app", "$1$2", "application.name", "(.+?)-[0-9a-f]{8,}(-[a-z]+)?"), "role", "$1", "aws.dsql.session.role.arn", ".*/(.+)"))', time="WINDOW_END", region="REGION")

# Loop shape, step 1b: the raw application names of the caller
execute_promql_query(query='sum by ("application.name")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"="CHILD", "aws.dsql.session.role.arn"=~".*/ROLE_NAME"}[24h]))', time="WINDOW_END", region="REGION")

# Loop shape, step 2: possible parents from the caller (>= 2 rows per call, >= 100 calls, at most `CALLS_HIGH` calls) whose rows are between `ROWS_LOW` and `ROWS_HIGH`
execute_promql_query(query='sum by ("db.query.id")(sum_over_time({"aws.dsql.query.rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME"}[24h])) >= ROWS_LOW <= ROWS_HIGH and on ("db.query.id") ((sum by ("db.query.id")(sum_over_time({"aws.dsql.query.rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME"}[24h])) >= 100)) >= 2) and on ("db.query.id") (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME"}[24h])) <= CALLS_HIGH)', time="WINDOW_END", region="REGION")

# Loop shape, step 3: child calls per parent row in each 5-minute step
execute_promql_range_query(query='scalar(sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME", "db.query.id"="CHILD"}[5m]))) / sum by ("db.query.id")(sum_over_time({"aws.dsql.query.rows", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME", "db.query.id"=~"PARENT1|PARENT2"}[5m]))', start="WINDOW_START", end="END_CEIL", step="300s", region="REGION")

# Loop shape, step 4: child calls in each 5-minute step
execute_promql_range_query(query='sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "application.name"="APP", "aws.dsql.session.role.arn"=~".*/ROLE_NAME", "db.query.id"="CHILD"}[5m]))', start="WINDOW_START", end="END_CEIL", step="300s", region="REGION")

# Peak 15-minute calls per second in the window (bursty traffic)
execute_promql_query(query='topk(10, max_over_time((sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[15m])) / 900)[24h:15m]))', time="WINDOW_END", region="REGION")

# Read DPU per call, and its median (read-heavy with few rows: combine with rows per call < 0.5)
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.read_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) >= 100))', time="WINDOW_END", region="REGION")
execute_promql_query(query='quantile(0.5, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.read_dpu", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) >= 100))', time="WINDOW_END", region="REGION")

# Storage share of time, statements with >= 100 calls
execute_promql_query(query='topk(10, sum by ("db.query.id")(sum_over_time({"aws.dsql.query.storage.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) / (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) > 0) and on ("db.query.id") (sum by ("db.query.id")(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h])) >= 100))', time="WINDOW_END", region="REGION")
```

## Trends

Set `[W]` equal to `step`.

- **Daily totals:** instant queries with no offset for the last day, then `offset 1d`–`7d` (`offset 0d` returns an error). **MUST NOT** use a range query with a 1-day step: its points align to 00:00 UTC.
- **Phase 1 baseline check:** run the first two templates with `[W]` and W in seconds in place of `[24h]` and `86400`, at `offset 1d`–`7d`.
- **Adjacent baseline:** add W to every offset; for example, W = 3h gives `offset 27h`, `offset 51h`, … `offset 171h`.
- **`TotalDPU`:** one [`get_metric_data`](#cluster-dpu-totals) call per day or block, with `start_time` / `end_time` moved by 1 day for the comparison (no PromQL `offset`).
- **Statement DPU:** run the calls templates once for each of the four DPU metrics in place of `aws.dsql.query.calls` (no `/ 86400` or `/ 21600`), and add the results.
- **DPU per call of one statement:** in the mean-latency templates (the daily one, and the 300-second one; for a 6-hour step, use `[6h]` and `step="21600s"`), put each DPU metric in place of `aws.dsql.query.time`, add the four results, and drop `* 1000`. Add `"db.query.id"="QID1"` to every selector.

```promql
execute_promql_query(query='sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h] offset 1d)) / 86400', time="WINDOW_END", region="REGION")
execute_promql_query(query='sum(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h] offset 1d)) / sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[24h] offset 1d)) * 1000', time="WINDOW_END", region="REGION")
execute_promql_range_query(query='sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID"}[6h])) / 21600', start="SPAN_START", end="END_CEIL", step="21600s", region="REGION")
execute_promql_range_query(query='sum(sum_over_time({"aws.dsql.query.time", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"="QID1"}[5m])) / sum(sum_over_time({"aws.dsql.query.calls", "@resource.aws.dsql.cluster_id"="CLUSTER_ID", "db.query.id"="QID1"}[5m])) * 1000', start="BLOCK_START", end="BLOCK_END", step="300s", region="REGION")
```

The cluster calls trend with `[5m]` at a 300-second step also gives the share of active steps for the bursty check. **Run share of one statement** (the partial-window check in Phase 4 and the one-time check in Phase 5): run the active-hours template of [Discovery](#discovery) with `"db.query.id"="QID1"` and `start` = the window (or baseline) start, and count the full hours that return a point, out of the full hours of the window (leave out partial points, as in `END_CEIL`). When W < 6 h, use `[5m]` and `step="300s"`, and count 5-minute steps. A job that runs every hour is active in 24 of 24 hours; a 2-hour one-time load, in 2 of 24.

## SQL Text

The normalized SQL text is in the log group `/aws/dsql/normalized-sql-text`, one log stream per cluster, named with the cluster ID. Aurora DSQL writes each text again at least every 3 hours while the statement runs. `start_time` **MUST** be at least 3 hours before the window start; `end_time` is the current time. Write both with a `+00:00` offset ([rules](#placeholders-and-rules)). For gone query IDs, which ran only in a baseline, start 3 hours before the baseline start (`BASELINE_START_MINUS_3H`). Send about 200 IDs per query; a result of exactly `limit` rows is truncated, so split the list.

```
execute_log_insights_query(
  log_group_names=["/aws/dsql/normalized-sql-text"],
  query_string='fields queryId, normalizedText | filter @logStream = "CLUSTER_ID" and queryId in ["QID1","QID2"] | stats latest(normalizedText) as text by queryId',
  start_time="WINDOW_START_MINUS_3H", end_time="CURRENT_TIME", limit=250, max_timeout=120, region="REGION"
)
```

Handle each result status as in [Error Handling](statement-workflow.md#error-handling).
