# Change report — UAT defect fixes, 21–22 December 2026

Prepared by Claude (AI coding assistant) for the product owner. This report lists every change
made to the Ife Digital Solution V2 code in two working sessions, why each change was made,
how it was tested, and what still needs a human decision.

## 1. Where the changes are

| Location | State |
| --- | --- |
| Local project `~/Desktop/Ife_Digital_Solution_V2` | Branch `fix/uat-part2-defects`, created from `main` at commit `5849868`. **All changes are uncommitted.** `main` is untouched. |
| Test server `https://178-105-150-16.sslip.io` (Hetzner, `/opt/ife-trial`) | Session 1 changes deployed on 21 Dec; session 1 + 2 deployed on 22 Dec. The previous build is kept at `/opt/ife-trial/app.prev`. |
| Real shop data (`db.sqlite3` on the laptop) | Not touched. All manual testing used a separate test shop on the test server. |

## 2. Session 1 (21 Dec) — defects found while preparing UAT guide Part 2

| No. | Defect | Cause | Fix | Files |
| --- | --- | --- | --- | --- |
| 1 | Purchase and purchase-return pages showed programmer names such as `gross_purchase_reference` instead of labels, in every language. | Templates looped over a Python dict and printed its keys. | Added shared, translatable label maps and a `labelled_settlement_totals()` helper; both pages now receive `(label, value)` pairs. | `apps/expenses/services.py`, `apps/purchasing/views.py`, `templates/purchasing/purchase_detail.html`, `templates/purchasing/purchase_return_detail.html` |
| 2 | Some error messages appeared as `['Supplier payment cannot exceed …']` with brackets and quotes. | Views used `str(error)` on a Django `ValidationError`, which prints the Python list. 30 places. | New helper `error_text()` returns plain text for `ValidationError` and `PermissionDenied`; all 30 places use it. | `apps/forms.py`, `apps/purchasing/views.py`, `apps/expenses/views.py`, `apps/inventory/views.py`, `apps/documents/views.py` |
| 3 | Stock-count review could not be saved: “Snapshot cost cannot be replaced for this stock-count line.” | The review form pre-filled the “exceptional unit cost” box with the automatic snapshot cost, then rejected any value in that box when no exceptional cost was needed. | The two exceptional-cost fields are now shown only when a line needs them (positive variance on an item with zero average cost). The service-layer rule is unchanged. | `apps/inventory/forms.py` |
| 4 | Stock-count worksheet, review and detail pages showed “Stock unit:” with no unit. | `StockCountLine.stock_unit_snapshot` had no `choices`, so `get_stock_unit_snapshot_display` did not exist. | Added `choices=StockUnit.choices` (same as every other unit field). Django generated a migration that changes no database columns. | `apps/inventory/models.py`, `apps/inventory/migrations/0007_alter_stockcountline_stock_unit_snapshot.py` |
| 5 | Attendance correction history said “Status changed from Present to Present”. | Template always printed status, check-in and check-out lines. | Each line is shown only when that value changed. No new wording. | `templates/attendance/attendance_detail.html` |
| 6 | Some form labels stayed in English on Amharic and Afaan Oromoo pages (e.g. “Supported languages”, “Indicator type”, “Check in at”, “Settlement type”, “Operation type”). | Fields had no explicit label, so Django generated English labels that were never in the translation catalogues. | Gave the fields explicit translatable labels and added 14 entries to each catalogue. | `apps/attendance/forms.py`, `apps/expenses/forms.py`, `apps/inventory/forms.py`, `apps/public_profiles/forms.py`, `locale/am/…/django.po/.mo`, `locale/om/…/django.po/.mo` |

Reported but **not** changed: the sign-in rate limit. Investigation showed it is already per
account per network (10 tries / 5 minutes) plus a separate per-network limit (100 / 5
minutes), so testers on a shared mobile network do not block each other. The UAT guide was
corrected instead.

## 3. Session 2 (22 Dec) — issues reported by the product owner

| No. | Issue reported | Cause | Fix | Files |
| --- | --- | --- | --- | --- |
| 7 (security) | On a shared computer where the owner was still signed in, a cashier opening her invitation link was sent into the **owner's** account. | `staff_invitation_accept` (and `owner_registration`) redirected any signed-in visitor to the dashboard. | Both now show a “Sign out first” page naming who is signed in, with a **Sign out and continue** button that returns to the same link. The sign-in page warns when someone is still signed in, and the menu now shows “Signed in as *name* (*role*)”. | `apps/accounts/views.py`, `templates/accounts/signed_in_elsewhere.html` (new), `templates/registration/login.html`, `templates/base.html`, `static/css/app.css` |
| 8 | Leaving the browser without signing out, the account was still open hours later. | Sessions lasted 8 hours of inactivity; browsers that restore tabs keep the session cookie. | Default inactivity limit lowered to **1 hour** (each request restarts the clock). Still configurable with `DJANGO_SESSION_COOKIE_AGE`. Not shorter, because offline sale drafting relies on the session lifetime. | `config/settings.py`, `.env.example` |
| 9 | Registering with an email that already has an account showed “Check your email” but nothing arrived. | Deliberate privacy design: the page must not reveal which emails have accounts, and no email was sent. | The page stays identical (no account enumeration), but the **existing account holder now receives an email** explaining that they already have an account, with sign-in and password-reset links. The page text now says this. | `apps/accounts/services.py`, `apps/accounts/views.py`, `templates/accounts/owner_registration_submitted.html` |
| 10 | Request: show/hide option on password fields. | — | New script adds a **Show password / Hide password** button after every password field (accessible: `aria-pressed`, `aria-controls`). Fields are always hidden again on submit. Labels are translatable. | `static/js/password-toggle.js` (new), `templates/base.html`, `static/css/app.css` |

New wording for items 7–10 was added to both catalogues (12 entries each).

## 4. Tests

| Test | What it proves |
| --- | --- |
| `apps/expenses/tests/test_views.py` — extended `test_purchase_detail_shows_operational_settlement_summary_to_owner` | Purchase page shows readable labels and no raw keys. |
| `apps/expenses/tests/test_views.py` — `test_supplier_overpayment_error_is_plain_text` (new) | Error message is plain text, no brackets. |
| `apps/inventory/tests/test_stock_count_views.py` — `test_review_saves_explanation_as_rendered_and_shows_stock_unit` (new) | Review page shows “Pair”, has no exceptional-cost fields, and saves the explanation as rendered. |
| `apps/attendance/tests/test_views.py` — `test_correction_history_lists_only_changed_values` (new) | Only changed values appear in correction history. |
| `apps/public_profiles/tests/test_views.py` — `test_profile_form_labels_are_translated` (new) | Amharic and Afaan Oromoo labels appear on the public-profile page. |
| `apps/accounts/tests/test_onboarding_views.py` — `test_invitation_link_on_owner_device_requires_sign_out` (new) | Invitation link with the owner signed in shows “Sign out first”, not the owner’s account; sign-out returns to the link. |
| `…` — `test_signed_in_owner_sees_who_is_signed_in` (new) | Menu and sign-in page show who is signed in. |
| `…` — `test_registration_on_signed_in_device_requires_sign_out` (new) | Registration page does not carry a signed-in user forward. |
| `…` — `test_registration_response_does_not_enumerate_existing_account` (**changed expectation**) | Page response still identical for existing accounts; the test now expects exactly one “You already have an Ife account” email to the existing address and no verification link. **This intentionally reverses an earlier reviewed decision (no email at all), at the product owner’s request (item 9).** |

Results:
- Session 1: full suite **468 tests OK** (37 skipped).
- Session 2: full suite **471 tests OK** (37 skipped), including the 4 new account tests.
- `manage.py check`: no issues. `makemigrations --check`: no missing migrations.
- **Not run locally:** Ruff and mypy (not installed in the local virtual environment). CI runs both. One typing issue was fixed in advance (`labelled_settlement_totals` uses `Mapping[str, Promise]` for lazy labels).

Manual verification on the test server (session 1): every fix was re-checked with a test shop — labels, plain errors, stock-count review saved first time with unit shown, attendance history, Amharic and Afaan Oromoo labels.

Manual verification on the test server (session 2), with the owner signed in:
- the menu shows “Signed in as Smoke Tester (Owner)”;
- a cashier invitation link shows “Sign out first” instead of the owner’s dashboard;
- **Sign out and continue** returns to the invitation and shows the join form;
- the sign-in and registration pages warn that someone is still signed in;
- registering with an already-used email shows the normal page and sends the “already have an account” email;
- the inactivity limit on the server is 3,600 seconds;
- the password-toggle script is served.

The Show/Hide button itself was not checked visually: the browser tool was unavailable.

## 5. Decisions and follow-ups for humans

1. **Translations (26 entries per language):** all new Amharic and Afaan Oromoo text is a draft, marked in the `.po` files with `#. Draft translation; needs native-speaker review.` AGENTS.md requires native-speaker review before acceptance.
2. **Item 9 changes a reviewed privacy decision** (see section 4). Confirm you accept emailing existing account holders.
3. **Item 8 inactivity limit:** 1 hour is a balance between shared-device safety and offline sales. Adjust with `DJANGO_SESSION_COOKIE_AGE` if shops find it too short or too long.
4. **Commit and review:** nothing is committed. Suggested next step: commit on `fix/uat-part2-defects`, run CI (Ruff, mypy, tests), and open a pull request for independent review.
5. Not changed (known limits): supplier payments and refunds accept only Cash or Telebirr; Telebirr references are typed or confirmed by hand and not verified with Telebirr.

## 6. Deployment record

| Date | Action |
| --- | --- |
| 21 Dec 2026 | Session 1 working tree deployed to the test server; migration `inventory.0007` applied; fixes re-verified live. |
| 22 Dec 2026 | Session 1 + 2 working tree deployed to the test server after the full suite passed; fixes re-verified live (section 4). |
