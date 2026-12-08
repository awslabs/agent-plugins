# Gen 2: Auth Backend (defineAuth)

`defineAuth` in `amplify/auth/resource.ts`: login methods, MFA, passwordless, Cognito triggers, groups and guest access. Common mistakes: trigger not in `triggers: {}`; `updateMFAPreference()` before `'DONE'`. Social and enterprise login: `gen2-auth-social.md`; sign-in UI: `gen2-auth-web.md`, `gen2-auth-mobile.md`.

```typescript
// amplify/auth/resource.ts
import { defineAuth } from '@aws-amplify/backend';
export const auth = defineAuth({
  loginWith: { email: true },          // phone: true for SMS-based login
  userAttributes: { preferredUsername: { required: false } },
  multifactor: {                       // optional MFA
    mode: 'REQUIRED',                  // all users; 'OPTIONAL' lets users opt in
    totp: true,
    // sms: true,                      // needs a phone number (phone login or userAttributes.phoneNumber); required when loginWith.phone is on
    // email: true,                    // needs an SES sender (senders.email), accountRecovery other than 'EMAIL_ONLY' (the email-login default), and email login or an email attribute
  },
});

// amplify/backend.ts
import { defineBackend } from '@aws-amplify/backend';
import { auth } from './auth/resource';
defineBackend({ auth });
```

MFA: the Authenticator handles every step; custom UI MUST handle the MFA setup and challenge steps (`CONTINUE_SIGN_IN_WITH_TOTP_SETUP`, `..._MFA_SETUP_SELECTION`, `..._MFA_SELECTION`, `CONFIRM_SIGN_IN_WITH_TOTP_CODE`; table in [Web Authenticator and flows](gen2-auth-web.md#web-authenticator-and-flows)). Call `updateMFAPreference()` only after `signInStep` is `'DONE'`: before that there is no session, and it rejects with `UserUnAuthenticatedException` ("User needs to be authenticated to call this API.").

**Passwordless** methods combine with each other and with passwords, but not with `multifactor: { mode: 'REQUIRED' }` (`InvalidPasswordlessConfigError`):

```typescript
loginWith: {
  email: { otpLogin: true }, // email OTP
  phone: { otpLogin: true }, // SMS OTP
  webAuthn: true,            // passkeys
},
```

The React Authenticator shows email OTP, SMS OTP and passkeys by itself once configured. Swift and Android need the user-choice flow (`authenticationFlow: .userChoice()`, `AuthenticationFlow.UserChoice()`; [gen2-auth-mobile.md](gen2-auth-mobile.md)); the Angular, Vue, React Native and Flutter Authenticators have no passwordless screens. A custom OTP/passkey UI MUST call `signIn` with `options: { authFlowType: 'USER_AUTH' }` (otherwise it signs in with SRP and never returns these steps), then handle `CONTINUE_SIGN_IN_WITH_FIRST_FACTOR_SELECTION` and `CONFIRM_SIGN_IN_WITH_EMAIL_CODE` / `_SMS_CODE`. Apple passkeys need iOS 17.4+, macOS 13.5+ or visionOS 1.0+.

**Cognito triggers** MUST be both defined with `defineFunction` AND registered in `triggers: {}`; unregistered, one deploys and never fires (silent no-op). Handlers need `@types/aws-lambda`.

```typescript
// amplify/auth/resource.ts
import { preSignUp } from './pre-sign-up/resource';   // defineFunction({ name: 'pre-sign-up' })
import { postConfirmation } from './post-confirmation/resource';
export const auth = defineAuth({
  loginWith: { email: true },
  triggers: { preSignUp, postConfirmation }, // also: preAuthentication, postAuthentication, createAuthChallenge, defineAuthChallenge, verifyAuthChallengeResponse, preTokenGeneration, customMessage, userMigration
});
```

A trigger that writes `defineData` records goes through the data API: `a.schema({...}).authorization(allow => [allow.resource(postConfirmation)])`, then the data client in the handler. Give the model an owner field (`UserProfile: a.model({ email: a.string(), profileOwner: a.string() }).authorization(allow => [allow.ownerDefinedIn('profileOwner')])`) and set it, or the user's own `UserProfile.list()` returns nothing. If the deploy reports a circular dependency between the auth, data and function stacks, set `resourceGroupName: 'auth'` in the trigger's `defineFunction`.

```typescript
// amplify/auth/post-confirmation/handler.ts
import type { PostConfirmationTriggerHandler } from 'aws-lambda';
import { Amplify } from 'aws-amplify';
import { generateClient } from 'aws-amplify/data';
import { getAmplifyDataClientConfig } from '@aws-amplify/backend/function/runtime';
import { env } from '$amplify/env/post-confirmation';
import type { Schema } from '../../data/resource';
const { resourceConfig, libraryOptions } = await getAmplifyDataClientConfig(env);
Amplify.configure(resourceConfig, libraryOptions);
const client = generateClient<Schema>();
export const handler: PostConfirmationTriggerHandler = async (event) => {
  const { email, sub } = event.request.userAttributes;
  await client.models.UserProfile.create({ email, profileOwner: `${sub}::${event.userName}` });
  return event;
};
```

**Groups and guest access.** Groups appear in rules: data `allow.group('Admins')` / `allow.groupsDefinedIn(...)`, storage `allow.groups(['Admins'])`, generation routes `allow.group()`.

Guest (unauthenticated) access is enabled by default: the Cognito Identity Pool is created with `allowUnauthenticatedIdentities: true`, no opt-in. Unless the app needs guests, turn it off (the `backend.ts` lines below): any visitor gets a guest identity and its role. Data uses it through `allow.guest()`, whose calls use the `identityPool` mode (`'iam'` is a deprecated name for it): make it the default, or pass `{ authMode: 'identityPool' }` per call:

```typescript
const schema = a.schema({
  Todo: a.model({ content: a.string() }).authorization(allow => [
    allow.guest().to(['read']), // unauthenticated read
    allow.owner(),              // owners CRUD
  ]),
});
export const data = defineData({
  schema,
  authorizationModes: {
    defaultAuthorizationMode: 'identityPool',      // guest calls by default
    apiKeyAuthorizationMode: { expiresInDays: 7 }, // optional extra mode
  },
});
```

Only when no data rule uses `allow.guest()` and no storage path uses `allow.guest`, turn guest access off in `backend.ts`:

```typescript
const { cfnIdentityPool } = backend.auth.resources.cfnResources;
cfnIdentityPool.allowUnauthenticatedIdentities = false;
```

Guest access gives unauthenticated users IAM-authorized access: in production you SHOULD confirm it is needed, prefer `allow.authenticated()`, and keep it read-only on non-sensitive models.
