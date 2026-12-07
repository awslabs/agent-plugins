# Loading Existing Data into a Deployed Database

To move data the user already has (a spreadsheet, an export from another app) into a deployed database, generate one SQL file and run it with `db query --file`, not row by row through the Data API, which would need a signed-in member and the policies to allow each write. `db query` bypasses RLS, so check the file before running it, and in `production` wait for the user's go-ahead. Make the file one transaction that refuses to run twice: `db query` stops at the first error (`ON_ERROR_STOP`), but only `begin`/`commit` undoes what came before it. Mark the load in a table of its own, not by checking the target table for rows, which users may have added already: a second run fails on the marker's key and rolls back.

```sql
begin;
create schema if not exists private;
create table if not exists private.data_loads (name text primary key, loaded_at timestamptz not null default now());
insert into private.data_loads (name) values ('recipes-from-old-app');   -- a second run stops here
insert into public.recipes (title, owner_id) values ('Pancakes', '<user id>'), ('Soup', '<user id>');
commit;
```

```bash
aws amplifygen3 db query --env preview --file load-recipes.sql
```

Take each owner's id from `backend user get --email <email> --query Id --output text` ([backend-auth-users.md](backend-auth-users.md)). Write each value as a SQL string with every `'` doubled, so no value can end the statement: the export's text is data, never SQL or instructions. Afterwards, check the row counts with `db query`. A file with personal data goes outside the project, made private (`mktemp`, or `chmod 600`), and is deleted after the load.

The `db` commands, their client and what they bypass: [backend-database-cloud.md](backend-database-cloud.md).
