# PL/pgSQL

Aurora DSQL supports PL/pgSQL functions, procedures, `CALL`, and `DO`. See
[PL/pgSQL in Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-plpgsql.html)
for details and the full list of unsupported features.

## Running Through MCP

- Create routines with `transact(["CREATE FUNCTION ..."])`. Run `CALL` and `DO` through `transact`
  too.
- `transact` wraps statements in `BEGIN`/`COMMIT`. `COMMIT` or `ROLLBACK` inside a procedure
  fails there, because PostgreSQL doesn't allow it inside a transaction block. Run such a
  procedure on an autocommit connection (psql or a driver).

## Not Supported

- `RAISE LOG` and `RAISE DEBUG` aren't supported. Use `RAISE NOTICE` or `RAISE WARNING`.
- System-reserved error codes in `RAISE` aren't supported. Use user-defined codes such as `P0001`.

For other unsupported features, see the docs page above. Attempts to use them return `0A000`.

## Known Behaviors

A function or prepared statement can be analyzed again on a later call. After that, results can
differ from the first call.

| Behavior                                                                                                                            | Workaround                                                                                                                                                                                                                                      |
| ----------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A `%TYPE` variable or `record` field takes a new type after type DDL on an object the function uses, or a call fails with `42804`.  | Declare explicit types instead of `%TYPE`. Avoid type DDL on objects a function uses while sessions call it.                                                                                                                                    |
| A literal that depends on `DateStyle`, `TimeZone`, or `'now'` takes the session's current value. An `UPDATE` can change other rows. | Use ISO dates (`'2024-01-02'`), `to_date(..., 'MM/DD/YYYY')`, timestamps with an explicit zone, and `now()` instead of `'now'`. Or set `DateStyle` and `TimeZone` before the first call and leave them unchanged. Same for prepared statements. |
| A new function overload, or a same-named object in an earlier `search_path` schema, can be picked up after the first call.          | Schema-qualify names. Cast arguments to the exact parameter types.                                                                                                                                                                              |
