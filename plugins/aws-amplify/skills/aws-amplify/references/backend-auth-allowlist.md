# Only Listed People Can Sign In

For "only these people can use it" (a family app, a private tool), no single setting does it: close each way an account gets made, then gate the data on a list, so an account that slips through still reads nothing.

1. **Turn off sign-up:** `"emailAndPassword": { "enabled": true, "disableSignUp": true }` refuses `signUp.email` with `EMAIL_PASSWORD_SIGN_UP_DISABLED`, and a magic link or email OTP plugin needs its own `disableSignUp: true` under `plugins` (a magic link for an address with no account then sends nothing, but still answers `{ status: true }`) ([backend-auth-signup-email.md](backend-auth-signup-email.md)). Create each person's account yourself with `--email-verified`, since step 3 requires a verified email, and a password nobody sees, piped on stdin; each person sets their own through password reset ([backend-auth-users.md](backend-auth-users.md)). For sign-in with a social provider only, `"emailAndPassword": { "enabled": false }` (sign-in then answers `EMAIL_PASSWORD_DISABLED`).
2. **A social provider still creates an account on first sign-in**, whatever `disableSignUp` says, so the provider's own settings are the real gate. For Google: in the Google Cloud console, keep the OAuth consent screen's publishing status at Testing and add the people as its test users; Google then refuses everyone else.
3. **Gate the data on a members list**, checked in SQL, which requires a verified email (sign-up accepts unconfirmed addresses). Add the check to every policy on the private data as a separate `restrictive` policy: Postgres ORs permissive policies, so a members check added as one more permissive policy would let non-members keep their own rows and let members read everyone's. Keep no `anon` policy on those tables. Put the SQL below in a migration ([backend-migrations-create.md](backend-migrations-create.md)), then test as three users: a listed one with a verified email reads its rows, while an unlisted one and a listed one with an unverified email read none and are refused on insert.

```sql
create schema if not exists private;
create table private.members (email text primary key check (email = lower(email)));
create function private.is_member() returns boolean language sql stable security definer set search_path = ''
  as $$ select coalesce((auth.jwt()->>'email_verified')::boolean, false)
        and exists (select 1 from private.members m where m.email = lower(auth.email())) $$;
revoke execute on function private.is_member() from public, anon;
grant usage on schema private to authenticated;
grant execute on function private.is_member() to authenticated;
-- for each table of the members' data, beside its owner policies:
create policy "members_only" on public.notes as restrictive for all to authenticated
  using ((select private.is_member())) with check ((select private.is_member()));
-- for the app's own check (step 4): not a definer, it only calls the one above
create function public.am_i_member() returns boolean language sql stable set search_path = ''
  as $$ select private.is_member() $$;
revoke execute on function public.am_i_member() from public, anon;
grant execute on function public.am_i_member() to authenticated;
```

   `private.members` and `private.is_member()` are outside `public`, so the Data API never serves them. Add the people with `db query` (`insert into private.members (email) values (lower('<email>'))`; in `production` after the user's go-ahead), not in a migration, which would put their emails in git.
4. **In the app, sign out any session that is not on the list** right after sign-in, with `backend().rpc('am_i_member')`, rather than showing a "you're not a member" page.
5. **Then review the accounts:** `aws amplifygen3 backend user list --env <env>` shows any that sign-ups or tests left; offer to delete the ones not on the list, naming each and waiting for the user's yes ([backend-auth-users.md](backend-auth-users.md)).

The policy patterns these checks join, and how to test them as a user: [backend-auth-policies.md](backend-auth-policies.md).
