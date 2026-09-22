# Stage 11A: owner onboarding and staff access

## Status

Product-owner approved and implemented behind a disabled-by-default deployment gate.
Independent review, browser/device acceptance, production email delivery, native-language
review, security, privacy/legal, recovery, and operating approvals remain required before
public enablement.

On 22 September 2026, the product owner selected this sequence:

1. a platform administrator provisions the first controlled pilot; and
2. secure self-service owner onboarding and owner-managed staff access are built next.

This brief defines that next bounded stage. It reopens only the onboarding and membership
portion of the previously deferred Stage 11. Subscription plans, billing, plan enforcement,
support administration, and unrestricted SaaS launch remain deferred.

The product owner approved the complete scope. The implementation does not itself approve
public enablement or close any named human gate.

## Goal

Allow a business owner to:

1. register a personal account with a verified email address;
2. create one business and its first branch through a guided setup;
3. become that business's first owner atomically;
4. invite named staff without creating or sharing their passwords;
5. assign approved roles and branches;
6. revoke or change staff access safely; and
7. recover account access through a verified email workflow.

The stage must preserve the application's tenant, branch, audit, offline-draft, and
least-privilege boundaries. Registration or invitation must never create a partially
authorized business, guessable token, silent role elevation, or cross-tenant membership.

## Why this is a separate stage

The current product already has:

- email-based users;
- tenant-scoped businesses, branches, and memberships;
- owner, manager, cashier, and stock-employee roles;
- branch assignment validation;
- active membership resolution on every authenticated request;
- role-specific navigation and server-side authorization;
- shared-cache login and sensitive-action rate limiting;
- safe staff-entry QR that opens the ordinary login page; and
- offline-sale evidence tied to the drafting membership.

It does not have:

- public registration;
- email ownership verification;
- guided business or first-branch creation;
- owner-facing membership administration;
- single-use staff invitations;
- self-service password change or reset;
- immutable onboarding and membership lifecycle events; or
- production email-delivery readiness checks.

Adding these workflows changes the public attack surface and who can create tenants and
grant authority. It therefore requires its own approved data model, service boundaries,
abuse controls, recovery semantics, tests, and independent review.

## In scope

Stage 11A includes:

1. a deployment-controlled public owner-registration entry point;
2. email ownership verification using expiring, single-use, cryptographically random links;
3. a pending-registration record that stores only a digest of the verification token;
4. guided creation of one business and one first branch;
5. atomic creation of the first active owner membership;
6. collision-safe business slug and branch-code generation;
7. account password creation, authenticated password change, and email-based password reset;
8. an owner-only staff-access screen;
9. owner invitations for manager, cashier, and stock-employee roles;
10. required branch assignment for cashier and stock-employee invitations;
11. expiring, revocable, single-use staff invitations whose raw tokens are never stored;
12. invitation acceptance by a new user who chooses their own password;
13. an owner-visible staff list with role, assigned branch, invitation status, and active
    state;
14. owner-controlled invitation resend, revocation, membership activation/deactivation,
    role change, and branch reassignment;
15. immediate authorization re-evaluation after membership changes;
16. immutable onboarding, invitation, and membership lifecycle events;
17. generic public responses that do not reveal whether an email or business exists;
18. rate limits for registration, verification resend, invitation, invitation acceptance,
    login, password reset, and sensitive membership changes;
19. production SMTP configuration, delivery monitoring, and readiness checks;
20. security logging without raw tokens, passwords, session identifiers, or unnecessary
    personal data;
21. accessible and translation-ready owner and staff workflows;
22. PostgreSQL concurrency and tenant-isolation tests;
23. mobile and desktop browser acceptance for the complete owner-to-cashier journey;
24. updated administrator recovery, support, incident, and rollback procedures; and
25. independent Claude review before acceptance.

## Explicit exclusions

Stage 11A does **not** include:

- subscription plans, trials, billing, invoices, payment collection, or plan enforcement;
- support-agent impersonation or a custom support administration console;
- unrestricted creation of additional owner memberships;
- ownership transfer, owner deletion, business deletion, or tenant merge;
- self-service branch deletion;
- multi-branch stock transfers or consolidated transfer controls from Stage 10;
- inviting one email into multiple unrelated businesses;
- user-facing switching between multiple business memberships;
- SSO, social login, passkeys, SMS, WhatsApp, phone verification, or magic-link-only login;
- mandatory multifactor authentication;
- customer accounts, customer consent, loyalty, promotions, ordering, or delivery;
- public catalog checkout or Telebirr API integration;
- native Android or iOS applications;
- official identity or business-license verification;
- automated fraud decisions;
- arbitrary owner-authored email templates;
- machine translation or self-approval of Amharic and Afaan Oromoo text;
- unrestricted production launch.

Additional owners, ownership transfer, cross-business staff accounts, business switching,
MFA, billing, and support administration require later separately approved scopes.

## Decisions

### Decision 1: the first pilot remains administrator-provisioned

Stage 11A does not change the first controlled-pilot entry procedure. The pilot uses the
documented administrator path until Stage 11A is implemented, independently reviewed,
deployed with production email delivery, and explicitly enabled.

There must be no hidden or partially implemented signup link in the pilot. When self-service
registration is disabled, the public interface may explain that access is invitation-only
without revealing tenant or account data.

### Decision 2: self-service registration is deployment-controlled and off by default

A setting such as `SELF_SERVICE_SIGNUP_ENABLED` controls whether the registration route is
available. The production default is disabled. Enabling it requires:

- final HTTPS and secure-cookie configuration;
- approved shared rate limiting;
- production email delivery and monitoring;
- approved terms and privacy text;
- security and privacy/legal review;
- native-language review for any advertised non-English language; and
- a named incident and abuse-response owner.

Disabling registration stops new applications without affecting verified owners, pending
staff invitations, existing memberships, or ordinary login.

### Decision 3: email verification precedes business authority

The prospective owner first submits:

- full name;
- normalized email address;
- password and confirmation;
- business name;
- first branch name; and
- required operator terms/privacy acceptance.

Submission creates no active business authority. The system sends an expiring verification
link and returns a generic response whether the email is new, already registered, pending,
or ineligible.

Only successful verification may proceed to atomic business setup. Unverified registrations
expire without creating an active business, branch, or membership.

The acceptance record stores the approved document versions and timestamp. It does not
store the password, raw token, or IP address as ordinary product data.

### Decision 4: first-tenant creation is atomic and idempotent

Verification calls one transactionally safe service that:

1. locks or claims the pending registration;
2. verifies token digest, purpose, state, and expiry;
3. creates or activates the user;
4. creates one business;
5. creates one first branch;
6. creates one active owner membership;
7. records immutable lifecycle events; and
8. marks the registration consumed.

A replay returns the already completed result or a generic expired/used response; it must
not create another business, branch, user, or owner membership.

Constraint failures, concurrent verification, email collisions, and slug/code collisions
must become friendly form outcomes without exposing database details.

### Decision 5: generated identifiers are collision-safe

The owner chooses human-facing business and branch names. The service generates:

- a bounded unique business slug derived from the business name plus a collision-safe
  suffix when necessary; and
- a bounded first-branch code that is unique within the business.

Public responses must not reveal whether a requested slug, business name, email, or branch
code already exists. Owners may edit display names later through separately authorized
ordinary forms, but primary identifiers must not be used as proof of ownership.

### Decision 6: one first owner, with no self-service ownership transfer

The verified registrant becomes the first and only self-service-created owner. Stage 11A
does not let an owner invite another owner, demote themselves, deactivate themselves, or
transfer ownership.

The service and database rules must prevent an ordinary owner workflow from leaving a
business without an active owner. Lost-owner access remains a platform-administrator
recovery process with recorded approval.

### Decision 7: only the owner manages staff authority

Only an active owner membership may:

- invite staff;
- resend or revoke an invitation;
- activate or deactivate a staff membership;
- change a staff role; or
- change a staff branch assignment.

Managers cannot grant, elevate, or revoke memberships. They may see only the minimum staff
identity needed by existing operational workflows unless a later scope grants directory
access.

Every sensitive membership form must display the effective capabilities of the selected
role before confirmation.

### Decision 8: staff invitations create no shared password

The owner enters:

- staff full name;
- normalized email;
- role;
- assigned branch where required; and
- an optional short internal note that must not contain a password or sensitive data.

The service creates a pending invitation and emails a single-use acceptance link. The owner
never chooses or sees the staff member's password.

The acceptance link uses a cryptographically random token. Only a keyed digest is retained
in the database. Raw tokens must not appear in application logs, analytics, audit event
payloads, support notes, or URLs generated after consumption.

### Decision 9: invitations are bounded and replay-safe

Recommended defaults:

- invitation expiry: 72 hours;
- verification and invitation tokens: at least 256 bits of randomness;
- one active invitation per business and normalized email;
- resend invalidates the previous token and preserves event history;
- revoke invalidates the invitation immediately;
- successful acceptance marks the invitation consumed in the same transaction that creates
  the membership; and
- replay never creates a duplicate user or membership.

Expired, revoked, consumed, malformed, and unknown tokens return a generic safe outcome.
Owners see the invitation's state but never the token.

### Decision 10: Stage 11A supports one active business per ordinary user

The current middleware can resolve more than one membership, but the product has no
user-facing business switcher and offline drafts are owned by the active membership.

For this bounded stage:

- public owner registration is refused generically when the email already belongs to an
  active business user;
- staff invitation is refused to the owner with a safe owner-facing message when the email
  already has an active membership in another business;
- duplicate active membership in the same business is not created; and
- platform administrators resolve exceptional existing-account cases.

Supporting consultants or staff across multiple businesses requires a later business
switcher and explicit offline/security design.

### Decision 11: branch assignment is required where authority is branch-bound

Cashier and stock-employee invitations require one active branch from the same business.
Their membership cannot be accepted if the branch is inactive or belongs to another
business.

Manager invitations may use the existing optional assigned branch field, but the interface
must explain that the current manager role carries broader business capabilities than a
branch-bound cashier or stock employee.

Changing or deactivating a branch must not silently move staff. Affected memberships require
an explicit owner decision.

### Decision 12: permission changes take effect on the next request

Each authenticated request reloads the active membership. Deactivation, role change, or
branch reassignment therefore changes server authority on the next request without trusting
stale navigation or client state.

The UI must warn the owner that:

- open forms may fail after an access change;
- unresolved offline sale drafts retain the original drafting membership;
- a deactivated drafting membership produces rejected synchronization evidence rather than
  reassigned authorship; and
- staff should synchronize or preserve offline drafts before planned access changes.

The stage does not rewrite historical actor, receipt, cash, inventory, document, attendance,
or offline-sync evidence.

### Decision 13: password recovery uses verified email and generic responses

Stage 11A provides:

- authenticated password change;
- signed-out password-reset request;
- expiring single-use reset link;
- password reset completion; and
- confirmation that does not reveal whether an email exists.

Reset email and completion endpoints are rate-limited. Resetting a password invalidates the
reset token and follows the approved session-revocation policy.

If email delivery is unavailable, the named platform administrator uses the documented
out-of-band recovery process. Support personnel never request the old password.

### Decision 14: production email is an operational dependency

The application uses Django's email boundary with production SMTP configuration supplied
through secrets. The implementation must not commit credentials or add a provider-specific
SDK unless separately approved.

Readiness checks must reject production self-service enablement when:

- the console, file, in-memory, or dummy email backend is active;
- the public origin is not approved HTTPS;
- the sender identity is absent;
- required token and timeout settings are invalid; or
- the operator has not recorded a successful delivery test.

Email bodies contain only the minimum identity and action context. They must not contain
passwords, private business records, payment references, document data, or customer data.

### Decision 15: immutable lifecycle events complement current state

Current user, invitation, and membership rows represent current state. Append-only events
record at least:

- owner registration submitted;
- verification sent or resent;
- registration expired, rejected, verified, or completed;
- business, first branch, and first owner created;
- staff invitation created, resent, revoked, expired, accepted, or rejected;
- membership activated, deactivated, role changed, or branch changed;
- actor, target email digest or user, business, branch, previous state, new state, reason,
  and timestamp where applicable; and
- administrative recovery of an owner or invitation.

Events must not store passwords, raw tokens, session identifiers, email-body content, or
unnecessary request metadata. Ordinary application and admin paths must not edit or delete
event rows.

### Decision 16: public endpoints minimize account enumeration

Registration, resend, invitation acceptance, and password reset use generic responses where
specificity would reveal account existence.

Authenticated owners may receive actionable staff-management errors within their own
business, but must not learn the other business associated with an already-used email.

Security logs may record a keyed email digest and outcome code for abuse investigation.
They must not log raw tokens or passwords.

### Decision 17: all public and sensitive actions are rate-limited

Use the approved shared-cache sliding-window limiter with separate scopes for:

- owner registration;
- registration verification resend;
- registration verification;
- staff invitation creation and resend;
- invitation acceptance;
- password-reset request and completion;
- login; and
- owner membership changes.

Limits must combine appropriate IP, authenticated actor, business, and keyed email identity
without storing raw identifiers in cache keys. Rate-limit rejection returns no account
existence signal.

Rate limiting supplements rather than replaces CSRF protection, token expiry, token replay
protection, email verification, authorization, database constraints, and monitoring.

### Decision 18: owner signup does not publish the business

Creating a business through onboarding does not publish a public profile, expose products,
activate a Telebirr QR, open a cash session, create inventory, or authorize a pilot.

The owner must complete the existing controlled setup:

- catalog and variants;
- opening stock or purchasing;
- staff and role verification;
- Telebirr owner confirmation where used;
- public-profile configuration and selected products;
- staff-entry QR;
- training and go/no-go gates.

Self-service tenant creation is not the same as production acceptance.

### Decision 19: accessibility and language acceptance remain release gates

Registration, verification, invitation, acceptance, password, and staff-management forms
must:

- work by keyboard and at 320 CSS pixels;
- use programmatic labels, instructions, landmarks, focus handling, error summaries, and
  status announcements;
- avoid color-only status communication;
- preserve the current English fallback safely; and
- generate complete Amharic and Afaan Oromoo message catalogs.

Named native speakers and the product owner must approve translated security, invitation,
role, password, terms, and recovery text before those languages are advertised as complete.

### Decision 20: administrator recovery remains available but constrained

The Django administration boundary remains the break-glass path for:

- owner access recovery;
- stuck or exceptional invitation cleanup;
- correction of an invalid membership state;
- disabling abusive registration; and
- investigating lifecycle events.

Every break-glass action requires named authorization and an external incident or change
record. Stage 11A does not add support impersonation, silent login-as-user, or editable audit
history.

## Proposed data model

The exact names may follow repository conventions, but the implementation should include
directly scoped records equivalent to:

### OwnerRegistration

- UUID primary key;
- normalized email;
- full name;
- password stored only through the normal user password hasher or a safe pending-user
  design;
- requested business name;
- requested first-branch name;
- terms version;
- privacy version;
- accepted timestamp;
- token digest and token purpose;
- expiry, consumed, and invalidated timestamps;
- bounded status;
- attempt counters or event links where needed; and
- created and updated timestamps.

Pending passwords must never be stored as clear text or reversible ciphertext. Prefer
creating an inactive user with a normally hashed password, then activating it only when the
email is verified and tenant creation succeeds.

### StaffInvitation

- UUID primary key;
- direct business scope;
- normalized email;
- intended full name;
- intended role;
- assigned branch when required;
- token digest;
- expiry, consumed, revoked, and invalidated timestamps;
- inviter owner membership;
- accepted user and created membership nullable links;
- bounded status;
- optional safe owner note; and
- created and updated timestamps.

### AccessLifecycleEvent

- UUID primary key;
- direct business scope where applicable;
- event kind;
- actor user and actor membership nullable links for public/system events;
- target user, membership, invitation, registration, and branch nullable links;
- normalized outcome code;
- bounded structured previous/new state;
- safe reason;
- created timestamp; and
- no update or delete path through ordinary services or admin.

Database constraints should enforce:

- valid status/timestamp combinations;
- one active pending registration per normalized email;
- one active invitation per business and normalized email;
- one membership per business and user;
- same-business branch assignment;
- role-specific branch requirements where practical;
- consumed invitations linking to their created membership;
- immutable token purpose and ownership; and
- no owner role through a staff invitation.

## Service boundaries

Business-owned and authority-changing writes must use typed services, including:

- submit owner registration;
- resend owner verification;
- verify and complete owner registration;
- create, resend, revoke, expire, and accept staff invitation;
- activate or deactivate membership;
- change membership role;
- change assigned branch;
- request and complete password reset where custom evidence is required; and
- execute recorded administrator recovery.

Services must use `transaction.atomic`, row locking, database constraints, and savepoint
handling where needed. Views and admin actions must not directly assemble partial tenant or
membership state.

Email should be sent only after the database transaction commits. A delivery failure must
not create a second tenant or consume a token incorrectly; it must produce a recoverable,
observable state and safe resend path.

## Security and privacy requirements

- Use Django's password validators and password hashing.
- Generate tokens with a cryptographically secure source.
- Store only token digests and compare them in constant-time-capable framework boundaries.
- Bind each token to one purpose and record.
- Expire and invalidate tokens explicitly.
- Never accept business, role, branch, actor, or membership authority from hidden fields
  without server-side tenant revalidation.
- Protect authenticated writes with CSRF.
- Set private/no-store response caching for account and invitation pages.
- Limit token-page referrers to the site origin without suppressing the browser's CSRF
  `Origin` header; ordinary account pages retain the global same-origin policy.
- Avoid open redirects in login, verification, invitation, and reset flows.
- Do not place credentials, business-private data, or role authority in the staff-entry QR.
- Use generic public errors and structured safe security logs.
- Do not expose staff lists, invitation states, emails, or role assignments publicly.
- Do not reuse public-profile analytics for onboarding tracking.
- Do not send tokens to third-party analytics.
- Retain lifecycle evidence according to an approved policy without retaining raw secrets.

## Acceptance scenarios

### Owner registration

1. With self-service enabled, a new owner submits valid account, business, and branch data.
2. No active business authority exists before verification.
3. Verification creates exactly one active user, business, branch, and owner membership.
4. Replay does not duplicate any record.
5. Concurrent verification produces the same one completed onboarding result.
6. Expired, invalid, already-used, and wrong-purpose links fail generically.
7. Duplicate email and identifier collisions do not expose another tenant.
8. With self-service disabled, registration cannot create pending or active authority.

### Staff invitation

1. Owner invites a cashier to an active same-business branch.
2. Invitee chooses their own password and receives one cashier membership.
3. Replay, resend of an old token, revoked link, and concurrent acceptance do not duplicate
   the user or membership.
4. Cashier cannot invite staff, change roles, or access direct owner URLs.
5. Manager cannot grant or revoke memberships.
6. Owner cannot invite the owner role.
7. Cross-business and inactive-branch assignment fails safely.
8. Existing membership and other-business email cases do not leak private tenant details.

### Membership lifecycle

1. Owner changes cashier branch and authority changes on the next request.
2. Owner changes a selling role and existing offline evidence retains drafting identity.
3. Owner deactivates a membership and later reactivates it without rewriting history.
4. Owner cannot deactivate or demote the only owner.
5. Historical sales, cash, inventory, attendance, document, and invitation evidence retains
   the original actor and membership.

### Password and recovery

1. Authenticated user changes their password with current-password confirmation.
2. Reset request always returns the same public response.
3. One reset link works once and expires.
4. Reset completion follows the approved session-revocation policy.
5. Rate limits cover request and completion endpoints.
6. Administrator recovery remains possible and recorded when email is unavailable.

### Browser and accessibility

1. Complete owner registration on phone and desktop browsers.
2. Open verification and invitation links from representative email clients.
3. Complete invitation acceptance and first login at 320 CSS pixels.
4. Owner invites, revokes, deactivates, changes role, and changes branch by keyboard.
5. Error focus, announcements, labels, zoom, contrast, and reflow pass.
6. Staff-entry QR still opens only the ordinary HTTPS login page.

## Verification plan

The implementation must include:

- model and constraint tests;
- service success, replay, expiry, revocation, collision, and concurrency tests;
- owner-only authorization and direct-URL tests;
- tenant and branch isolation tests;
- account-enumeration and safe-response tests;
- token hashing and no-secret-logging tests;
- email `on_commit`, delivery failure, and resend tests;
- password validation and recovery tests;
- rate-limit boundary and shared-cache tests;
- offline drafting-membership regression tests after access changes;
- admin protection and immutable-event tests;
- SQLite coverage with documented lock-test skips where necessary;
- complete PostgreSQL affected-suite coverage;
- Ruff, formatting, mypy, Django checks, migrations, pre-commit, dependency audit, and
  deployment checks;
- mobile/desktop browser testing and recorded evidence;
- independent Claude review; and
- named security, privacy/legal, email-operations, translation, and product-owner approval
  before public enablement.

## Deployment and operator requirements

Production self-service remains disabled until the operator has:

- configured and test-delivered from the approved sender;
- established bounce, abuse, and delivery monitoring;
- set verification, invitation, and reset expiry values;
- approved shared-cache rate limits;
- published approved terms and privacy versions;
- named the registration-abuse and owner-recovery contacts;
- tested backup and restore of new onboarding, invitation, and event records;
- tested disable-registration and email-outage procedures;
- documented owner identity checks for break-glass recovery;
- completed Android, iPhone, desktop, email-client, QR, and accessibility acceptance; and
- recorded the independent and human approvals.

The rollback plan must preserve completed tenants and memberships. Disabling self-service is
the primary containment action; rollback must not delete verified businesses, users,
invitations, or lifecycle evidence.

## Approval record

The product owner approved the complete Stage 11A scope. That approval authorizes only owner
registration, first-business/branch setup, staff invitations, membership lifecycle, password
recovery, email readiness, tests, and documentation defined here. It does not authorize
billing, plans, additional owners, ownership transfer, multi-business users, support
impersonation, MFA, Stage 10 transfers, customer features, or unrestricted production
launch.
