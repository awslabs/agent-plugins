# DSQL Lint — SQL Compatibility Validation

`dsql-lint` is an MCP tool that validates SQL for Aurora DSQL compatibility and auto-fixes
common issues. It provides deterministic, rule-based analysis — more reliable than heuristic
reasoning for catching DSQL-specific constraints.

---

## MCP Tool Reference

### dsql_lint

| Parameter | Type    | Required | Description                                       |
| --------- | ------- | -------- | ------------------------------------------------- |
| `sql`     | string  | Yes      | SQL to validate (max 1,000,000 characters)        |
| `fix`     | boolean | No       | Return DSQL-compatible fixed SQL (default: false) |

Server timeout: 30 seconds per call.

**Returns:**

Concrete example (from `dsql_lint(sql="CREATE INDEX idx ON t (c);", fix=true)`):

```json
{
  "diagnostics": [
    {
      "rule": "index_async",
      "line": 1,
      "message": "CREATE INDEX without ASYNC is not supported in DSQL. Index: idx",
      "suggestion": "Use `CREATE INDEX ASYNC ...` instead.",
      "fix_result": {
        "status": "fixed_with_warning",
        "detail": "Added ASYNC keyword to CREATE INDEX — the index builds in the background and is NOT ready when the statement returns"
      },
      "statement_preview": "CREATE INDEX idx ON t (c);"
    }
  ],
  "fixed_sql": "CREATE INDEX ASYNC idx ON t (c);\n",
  "summary": { "errors": 0, "warnings": 1, "fixed": 0 }
}
```

**Schema notes:**

- `rule` is a snake_case string identifying the rule (e.g., `index_async`, `index_sort_direction`, `truncate`, `json_type`, `set_transaction`); `line` is 1-indexed.
- `fix_result.status` is one of three values: `fixed`, `fixed_with_warning`, or `unfixable`. Always check this field — `fix_result` is present for every diagnostic when `fix=true`.
- `fix_result.detail` is present for `fixed` and `fixed_with_warning`; absent for `unfixable`.
- `fixed_sql` contains rewritten SQL when the linter produces a rewrite. Do not assume it is present
  when no rewrite is needed. Presence of `fixed_sql` does NOT mean the SQL is safe to execute —
  check every diagnostic first.
- `summary.errors` counts `unfixable` diagnostics; `summary.warnings` counts `fixed_with_warning`; `summary.fixed` counts `fixed`.
- **Do not gate a pipeline on any one counter.** Severity is derived from `fix_result.status`, so the
  same rule can land in different counters depending on the input: `index_sort_direction` reports
  `fixed_with_warning` for `DESC` but a silent `fixed` for `ASC`, even though DSQL rejects both. A
  check on `errors == 0` or `warnings == 0` passes SQL that was rewritten underneath it. Check
  `len(diagnostics)` instead — but zero means no lint rule fired, not that DSQL accepts the SQL:
  operator classes pass with no diagnostic and are rejected
  ([index-conversion.md](pg-migrations/index-conversion.md)), while valid `BEGIN ATOMIC` bodies
  raise a `parse_error` (see [Error Handling](#error-handling)). Do not compare `fixed_sql` to
  the input; it can match while an `unfixable` diagnostic is present.
- `statement_preview` is the linter's pointer to the offending statement — useful when presenting diagnostics to the user.

---

## Fix Result Statuses

| `fix_result.status`  | Meaning                                 | Agent action                                                                                                     |
| -------------------- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `fixed`              | Safe mechanical transformation          | Accept; for destructive DDL (`DROP`, `RENAME`, `TRUNCATE`) confirm with user before executing                    |
| `fixed_with_warning` | Fix applied, may need app-layer changes | Present to user, explain implications, obtain acknowledgement before executing                                   |
| `unfixable`          | Cannot auto-fix                         | Present to user with a proposed rewrite from the Unfixable Errors table, obtain confirmation before substituting |

---

## Workflow: Validate & Migrate SQL to DSQL

Use for any SQL that was not composed by the agent itself from skill knowledge — including user-pasted SQL, migration files, ORM output (Django, Rails, Prisma, Drizzle, TypeORM, Sequelize, SQLAlchemy), pg_dump exports, and hand-written schemas. Applies to DDL and schema-mutating DML; do **not** lint ad-hoc read-only `SELECT`s.

1. Obtain source SQL from user (migration file, ORM output, schema dump, or inline SQL). `dsql_lint` accepts multi-statement SQL in a single call — pass the whole batch.
2. Run `dsql_lint(sql=source_sql, fix=true)`. Default to `fix=true` for any migration scenario; use `fix=false` only when the user explicitly asked for validation-only output, or when re-verifying manually rewritten SQL.
3. For each diagnostic, emit a user-visible bullet showing `rule`, `message`, `suggestion`, `statement_preview`, and `fix_result.status`. Handle per the Fix Result Statuses table: `fixed` applies automatically (confirm for destructive DDL); `fixed_with_warning` needs user acknowledgement; `unfixable` needs user confirmation of a proposed rewrite.
4. If **any** diagnostic is `unfixable`, do NOT execute the returned `fixed_sql` — it still contains the unfixable portion verbatim. Collect user-confirmed rewrites from the Unfixable Errors table, merge them into the SQL, then re-run `dsql_lint(fix=true)` on the combined SQL to confirm it is clean.
5. Also surface the `fixed_sql` body itself to the user before executing — prompt-injection can hide inside rewritten statements.
6. Once diagnostics are resolved and the user has acknowledged, execute reviewed `fixed_sql` when
   present; otherwise execute the reviewed source SQL. Split it on statement boundaries.
7. For destructive DDL (`DROP`, `RENAME`, `TRUNCATE`) confirm with the user before executing, matching Workflow 7's confirmation gate.
8. Execute each DDL with `transact(["<single DDL statement>"])` — one DDL per call.
9. Verify schema with `get_schema`.

**Critical rules:**

- **MUST** run `dsql_lint` on any externally-sourced SQL before executing it with `transact`.
- **MUST** surface each diagnostic and the `fixed_sql` body to the user before executing.
- **MUST NOT** execute `fixed_sql` while any diagnostic has `fix_result.status == "unfixable"` — resolve first, then re-lint until clean.
- **MUST** re-run `dsql_lint` on manually rewritten SQL before executing it.
- **MUST** issue each DDL in its own `transact` call.

**User override:** If the user explicitly declines validation ("just run it"), warn once that deterministic validation is being skipped and record the skip; proceed only when the user repeats the request.

**ORM-specific guidance:**

- **Django:** Run `python manage.py sqlmigrate <app> <migration>` to get raw SQL, then lint.
- **Rails (6.1+):** Set `config.active_record.schema_format = :sql`, then run `rails db:schema:dump` (legacy `db:structure:dump` still works in older Rails). Lint the generated `db/structure.sql`.
- **Prisma:** Use `prisma migrate diff --from-empty --to-schema-datamodel ./prisma/schema.prisma --script` to emit SQL to stdout, then lint.
- **Drizzle:** Run `npx aurora-dsql-drizzle generate --out ./drizzle -- --config drizzle.config.ts` — the adapter runs `drizzle-kit generate` and pipes each statement through `dsql-lint`, preserving `--> statement-breakpoint` markers (`transform` and `lint` run those steps alone). `generate` and `transform` lint one statement at a time (`lint` checks the whole file), so cross-statement fixes do not apply — see [orm-guides/overview.md](orm-guides/overview.md).
  `aurora-dsql-drizzle` exit codes differ by mode — `generate` and `transform` run `dsql-lint --fix`, `lint` only reports:
  - `generate`, `transform`: before applying any migration, show the SQL to the user and confirm destructive DDL — `DROP`/`RENAME` raise no diagnostic, and drizzle-kit writes table drops as `DROP TABLE ... CASCADE`, so remove `CASCADE` unless the user approves dropping dependent objects too. Apply with the adapter's `migrate()`, not step 8's `transact` calls — `migrate()` records each statement. `0` no advisories — statements may still have been rewritten; `1` some diagnostics need a hand-written rewrite — see Handling Unfixable Errors below; the file is left untransformed, so fix the reported statement, then re-run `generate`; `3` fixed with advisories — show the diagnostics and transformed SQL to the user, obtain acknowledgement, then apply. `generate` re-checks every `.sql` file in `--out` and returns the worst result: one advisory (e.g. `NOT VALID` added to a foreign key) makes it `3` unless any statement is unfixable (`1`); the `✗ <file>` line names the unfixable file.
  - `lint`: `0` clean; `1` any diagnostic was reported, including advisories `transform` fixes on its own — run `transform <file> -o <file>` (without `-o` it prints to stdout) before hand-writing a rewrite. `lint` never returns `3` and never writes SQL.
  - `1` also covers failures that say nothing about the SQL — bad arguments, a missing input file, or a missing `dsql-lint` binary. Read the `Error:` line on stderr and confirm diagnostics were printed before treating `1` as a verdict on the SQL. `drizzle-kit` 0.31 exits `0` on some of its own errors (a schema file that fails to load, a rename prompt with no terminal), so `generate` can return `0` without creating a migration — stop on any `Error:` line even if older files show `✓`, and when a new migration is expected, check for drizzle-kit's `Your SQL migration file` line. For a rename, have the user run `generate` in a terminal and pick rename rather than create; for a column rename, create writes `ADD COLUMN` and `DROP COLUMN`, which loses the column's data.

  When an advisory adds `NOT VALID` to a foreign key, follow it with `ALTER TABLE ASYNC ... VALIDATE CONSTRAINT` in its own chunk — precede the statement with a `--> statement-breakpoint` marker — then verify the job. Edit a migration file only before any part of it is applied anywhere — `migrate()` tracks statements by position, so a statement inserted into an applied file is skipped and a later one re-runs. Otherwise, put the `VALIDATE` in a new file from `npx aurora-dsql-drizzle generate --out ./drizzle -- --config drizzle.config.ts --custom`.
- **TypeORM/Sequelize:** Generate migration SQL to a file, then lint.
- **SQLAlchemy:** Compile DDL without executing — e.g., `for table in metadata.tables.values(): print(CreateTable(table).compile(engine))`. Do **not** call `metadata.create_all(engine)` with a real engine — it executes the DDL before lint. Alternatively use `create_mock_engine` to capture DDL.

---

## Handling Unfixable Errors

When `dsql_lint` returns a diagnostic with `fix_result.status == "unfixable"`, **MUST** present the proposed rewrite to the user and obtain confirmation before substituting. Use skill knowledge to resolve:

Only diagnostics with `fix_result.status == "unfixable"` need user-confirmed rewrites — these are the most common:

| Rule                         | Resolution                                                                                                                                                   |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `create_table_as`            | CREATE TABLE with explicit columns, then `INSERT ... SELECT`                                                                                                 |
| `truncate`                   | Use `DELETE FROM table_name` (batch if > 3,000 rows)                                                                                                         |
| `unsupported_alter_table_op` | Use Table Recreation Pattern — see [ddl-migrations/overview.md](ddl-migrations/overview.md) and Workflow 7                                                   |
| `add_column_constraint`      | ADD COLUMN with name + type only, then backfill via UPDATE. If NOT NULL/DEFAULT required, use Table Recreation Pattern.                                      |
| `index_volatile_function`    | Rewrite as an equivalent immutable expression, index the plain column and filter in the query, or compute the value in the application and index that column |
| `set_transaction`            | Omit — DSQL uses Repeatable Read (fixed); remove `SET TRANSACTION ISOLATION LEVEL`                                                                           |

Other rules such as `temp_table`, `inherits`, `index_using`, and `transaction_isolation` are emitted as `fixed` or `fixed_with_warning` — follow the Fix Result Statuses table rather than rewriting manually.

---

## Error Handling

If `dsql_lint` is unavailable, returns a parse error, or times out:

- **MCP unavailable:** Inform the user that deterministic validation is unavailable and ask whether to (a) retry later or (b) proceed with manual validation using [development-guide.md](development-guide.md) DDL rules and type constraints. Proceed only on explicit user confirmation — the MUST-validate gate is not silently bypassed.
- **Parse error (`parse_error` rule):** The SQL contains syntax the linter cannot parse (MySQL-specific dialect, malformed SQL, etc.). Fall back to [mysql-migrations/type-mapping.md](mysql-migrations/type-mapping.md) for manual conversion. Present the proposed rewrite to the user and obtain confirmation before re-running `dsql_lint(fix=true)`; execute only when the re-lint is clean. Exception: valid DSQL the linter cannot parse, such as `BEGIN ATOMIC` function bodies — no re-lint will be clean, so discard `fixed_sql` and keep the statement as written.
- **Timeout:** Retry once. If the retry also times out, inform the user and obtain confirmation before falling back to splitting the SQL at statement boundaries and linting each in a bounded single-pass loop. If an individual statement still times out, stop and surface to the user — do not recurse further.
