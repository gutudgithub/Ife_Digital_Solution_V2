# Controlled-pilot account provisioning

## Status and scope

The product owner selected administrator provisioning for the first controlled pilot on
22 September 2026. Stage 11A owner registration and owner-managed staff invitations are
implemented but disabled by default; they are not prerequisites for this one-business,
one-branch pilot and must remain disabled until their deployment gates are approved.

This procedure creates named accounts and tenant memberships through the standard Django
administration boundary. It must not use `seed_demo` in production. `seed_demo` is restricted
to debug environments and creates demonstration records that are not pilot evidence.

The procedure does not authorize unrestricted public registration, subscription billing,
additional owners, ownership transfer, or support impersonation.

## Responsibilities

- A named platform administrator provisions and recovers accounts.
- The product owner approves the exact pilot business, branch, owner, and staff roster.
- The business owner approves each cashier, manager, or stock employee and their branch.
- The deployment operator protects the administration URL with production HTTPS and limits
  staff access according to the approved security plan.
- Each person receives an individual account. Shared staff accounts are prohibited.

The platform administrator must not perform ordinary business transactions through the
Django administration site.

## Preconditions

Before creating pilot accounts:

- deploy the reviewed release behind the final CA-trusted HTTPS hostname;
- configure explicit hosts, secure cookies, CSRF origins, CSP, shared rate limiting, and
  monitoring;
- create a dedicated platform-administrator account with a unique strong password;
- confirm the approved business name and first branch name/code;
- confirm each operator's full name, unique email address, role, and assigned branch;
- agree on an approved out-of-band channel for delivering initial credentials;
- prepare an external provisioning record containing the requester, approver, operator,
  time, account email, business, branch, role, and result without recording passwords; and
- verify that the Stage 12 go/no-go gates remain tracked separately.

## Create the platform administrator

Run the standard Django command inside the production application environment:

```text
python manage.py createsuperuser
```

Use a dedicated platform-administrator email address. Do not reuse the business owner's
account and do not share the administrator credential.

## Provision the first business and owner

Sign in to `/admin/` over the approved HTTPS host, then create records in this order:

1. **Business**
   - enter the approved business name;
   - use a unique slug;
   - select clothing and footwear unless the approved pilot says otherwise; and
   - keep the business active.
2. **Branch**
   - select the new business;
   - enter the approved branch name and unique branch code; and
   - keep the branch active.
3. **User**
   - enter the owner's unique email address and full name;
   - create a unique initial password through the approved password process;
   - keep the user active;
   - do not grant Django staff or superuser status; and
   - do not reuse an account already assigned to another pilot business.
4. **Business membership**
   - select the business and owner user;
   - assign the approved branch;
   - choose `Owner`; and
   - keep the membership active.

Verify the owner can sign in through the ordinary `/login/` page and sees the expected
business, branch context, and `Owner` role. The owner must not use `/admin/`.

## Provision cashiers and other staff

For each approved operator:

1. create a separate active user with their unique email and full name;
2. do not grant Django staff or superuser status;
3. create one membership for the approved business;
4. assign the approved active branch;
5. select exactly one approved role:
   - `Cashier` for assigned-branch sales, cash sessions, sale-return drafts, and attendance;
   - `Stock employee` for assigned-branch receiving and stock-count entry;
   - `Manager` only when the owner explicitly approves broader catalog, inventory,
     purchasing, expense, public-profile, and reporting authority; or
   - `Owner` only for the already approved first owner;
6. keep the membership active; and
7. record the completed provisioning action without recording the password.

The administrator must verify that the assigned branch belongs to the selected business.
The model rejects cross-business branch assignment, but the operator must still review the
selection before saving.

## Credential delivery and first sign-in

- Deliver initial credentials only through the approved out-of-band procedure.
- Never print a password on the staff-entry QR. The QR contains only the HTTPS login URL.
- Require the operator to sign in while the administrator or owner confirms the displayed
  business and role.
- Do not let staff share browser profiles. Use separate controlled browser profiles or
  devices and sign out at the end of a shift.
- Resolve or explicitly preserve offline drafts before changing a cashier's access.
- Record completion of first sign-in and role verification in the external provisioning
  record.

Authenticated password change and generic email password reset are implemented. The named
administrator retains the exceptional recovery responsibility described in the Stage 12
runbook when email recovery is unavailable or identity requires out-of-band verification.

## Permission verification

Verify at least these boundaries before the operator starts work:

### Owner

- sees owner role and owner/manager navigation;
- can manage products, product images, Telebirr QR, staff-entry poster, and public profile;
- can perform the approved operational workflows; and
- does not have Django administration access unless they are separately approved as a
  platform administrator.

### Cashier

- sees cashier role and assigned branch;
- can create assigned-branch sale drafts, use the active Telebirr QR, post an observed
  manual reference, use cash sessions, prepare sale-return drafts, and record attendance;
- cannot configure Telebirr, manage the public profile, create catalog records, view
  reference cost, manage purchasing or expenses, or view performance reports; and
- receives permission denied or not found for restricted direct URLs.

### Stock employee

- can receive approved purchases and enter assigned-branch stock counts;
- cannot approve counts, post returns, adjust stock, or view private cost values beyond the
  existing approved role policy; and
- cannot sell unless the role is changed through an approved action.

### Manager

- receives the broad manager capabilities documented in the operating guide; and
- cannot activate, replace, deactivate, or remove the owner-controlled Telebirr QR.

## Access changes and staff departure

Use the narrowest safe action:

1. finish or preserve unresolved offline drafts and record any rejected sync evidence;
2. deactivate the business membership to remove tenant authority;
3. deactivate the user only when the person must lose access to every business;
4. do not delete the user, membership, branch, business, or operational evidence;
5. reassign operational duties rather than rewriting historical actor fields; and
6. record requester, approver, administrator, time, reason, previous role/branch, and new
   state in the external provisioning record.

Role and branch changes are effective when the application resolves the membership on the
next request. A deactivated drafting membership cannot silently transfer authorship of
offline sales; rejected synchronization attempts retain evidence.

The only active owner must not be deactivated without a separately approved recovery or
ownership-transfer procedure. The current product has no owner-transfer workflow.

## Account recovery

Follow the Stage 12 controlled-pilot runbook:

1. verify the person through the approved out-of-band process;
2. have the named platform administrator reset the password through Django administration;
3. deliver the replacement credential through the approved channel;
4. require a unique password not used for any other account;
5. revoke exposed sessions when necessary;
6. verify the ordinary login and expected role; and
7. record the action with `record_administrative_recovery`, without recording the password
   or reset link.

Email reset links, public signup, staff invitations, user password change, and immutable
membership lifecycle events are implemented by Stage 11A. For an administrator-provisioned
pilot, keep public signup disabled; the owner may use staff invitations only after email,
security, privacy/legal, translation, and operator procedures are approved.

## Pilot provisioning checklist

- [ ] Product owner approved the business, branch, dates, and named staff roster.
- [ ] Platform administrator uses a dedicated non-shared account.
- [ ] Business and branch were created and verified.
- [ ] One owner user and active owner membership were created.
- [ ] Every operator has a unique user and one approved role/branch membership.
- [ ] No business operator has Django staff or superuser access.
- [ ] Initial credentials were delivered through the approved channel.
- [ ] Owner and each staff member completed ordinary login and role verification.
- [ ] Cashier, stock, manager, and owner direct-URL boundaries were sampled as applicable.
- [ ] Staff-entry QR resolves only to the final HTTPS login page.
- [ ] Provisioning evidence excludes passwords, sessions, and reset tokens.
- [ ] Account-recovery and staff-departure contacts are named.
- [ ] `SELF_SERVICE_SIGNUP_ENABLED` matches the approved pilot mode and remains false unless
      every Stage 11A enablement gate is evidenced.
