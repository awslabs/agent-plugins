# PL/pgSQL

Aurora DSQL supports PL/pgSQL functions, procedures, `CALL`, and `DO`. `LANGUAGE sql` procedures
work too. See
[PL/pgSQL in Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-plpgsql.html)
for details.

`dsql_lint` versions before 0.2.23 report `LANGUAGE plpgsql`, `CREATE PROCEDURE`, and `DO` as
unsupported. Those reports are wrong; the cluster accepts them.

## Running Through MCP

- Create routines with `transact(["CREATE FUNCTION ..."])`. Run `CALL` and `DO` through `transact`
  too.
- `transact` wraps statements in `BEGIN`/`COMMIT`. `COMMIT` or `ROLLBACK` inside a procedure
  fails there, because PostgreSQL doesn't allow it inside a transaction block. Run such a
  procedure on an autocommit connection (psql or a driver).

## Not Supported

Each of these fails with `0A000` when the routine is created or the `DO` block runs.

- `BEGIN ... EXCEPTION WHEN ... END` blocks aren't supported. Handle errors in the application.
  `RAISE EXCEPTION` is supported.
- Explicit cursors (`CURSOR`, `REFCURSOR`, `OPEN`, `FETCH`, `MOVE`, `CLOSE`, and `FOR ... IN cursor`
  loops) aren't supported. Use a `FOR ... IN query` loop.
- `RAISE LOG` and `RAISE DEBUG` aren't supported. Use `RAISE NOTICE` or `RAISE WARNING`.
- System-reserved error codes in `RAISE` aren't supported. Use user-defined codes such as `P0001`.
- Triggers aren't supported. A `RETURNS trigger` function can be created, but `CREATE TRIGGER`
  fails, so move trigger logic to the application.

## Known Behaviors

A function or prepared statement can be analyzed again on a later call. After that, results can
differ from the first call.

| Behavior                                                                                                                            | Workaround                                                                                                                                                                                                                                      |
| ----------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A `%TYPE` variable or `record` field takes a new type after type DDL on an object the function uses, or a call fails with `42804`.  | Declare explicit types instead of `%TYPE`. Avoid type DDL on objects a function uses while sessions call it.                                                                                                                                    |
| A literal that depends on `DateStyle`, `TimeZone`, or `'now'` takes the session's current value. An `UPDATE` can change other rows. | Use ISO dates (`'2024-01-02'`), `to_date(..., 'MM/DD/YYYY')`, timestamps with an explicit zone, and `now()` instead of `'now'`. Or set `DateStyle` and `TimeZone` before the first call and leave them unchanged. Same for prepared statements. |
| A new function overload, or a same-named object in an earlier `search_path` schema, can be picked up after the first call.          | Schema-qualify names. Cast arguments to the exact parameter types.                                                                                                                                                                              |
