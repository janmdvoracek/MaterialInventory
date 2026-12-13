# Architecture

One Django project (`config`) with five apps. The four catalog apps hold reference data; `workorders` holds the jobs and refuellings, every page and every URL.

```
accounts ───┐
materials ──┤
machines ───┼──> workorders
locations ──┘
```

The catalog apps don't know about each other. The one exception is the `seed_data` command in `materials`, which loads all five CSVs.

> **This app does not track stock.** There are no receipts, shipments, balances or sufficiency checks. A job records what a worker says happened. If balances are ever wanted back, that is a new subsystem, not old wiring to re-enable.

---

## Data model

There are two kinds of entry. A job is one `WorkOrder` and the rows hanging off it:

```
WorkOrder #17  "Drcení kameniva"   location: Lom, performed_on: 2026-09-02
├── StockMovement  TRANSFORM_CONSUME  −20 t  Kámen
├── StockMovement  TRANSFORM_PRODUCE  +14 t  Frakce 8/16
├── StockMovement  TRANSFORM_PRODUCE   +6 t  Frakce 4/8
├── MachineUsage   Drtič  reading 12 345, 20 t
├── WorkerHours    novak 6 h, svoboda 4 h
├── JobPhoto       ×2
└── collaborators  [svoboda]
```

A refuelling is one `Refuelling` and its fill-ups:

```
Refuelling #5   performed_on: 2026-09-02, notes: "…"
├── MachineRefuel  Drtič     source: Nádrž dílna      40 l
└── MachineRefuel  Bagr CAT  source: Nádrž dílna      65 l
```

| Model | One row is | Notes |
|---|---|---|
| `StockMovement` | one material line | `quantity` is **signed**: negative = consumed, positive = produced. Always tonnes. The name is historical. |
| `WorkerHours` | one person's labour on the job | One per person per job (`UniqueConstraint`). |
| `MachineUsage` | one machine that ran | `hours` is the **hour-meter reading**, not run time. `hours` and `tons` are nullable, meaning unknown. |
| `MachineRefuel` | one machine's fill-up, on a `Refuelling` | `litres`, not nullable. `source` (a `FuelSource`) is optional. |
| `JobPhoto` | one uploaded photo | Up to 10 per job. |

Shared rules:

- **Rows have no timestamp of their own.** Their date is their entry's `performed_on`. `job_edit` and `refuel_edit` delete and rewrite rows, so an insert time would drift to the day of the correction.
- **Every row cascades when its entry is deleted**, so `job_delete`, `refuel_delete` and the admin's delete are all a plain `.delete()`.
- **`collaborators` is derived** from the hours rows: `WorkOrder.derive_collaborators` sets it to everyone with hours on the job except its author. The job form calls it from `WorkersSection.write`, and the admin from `WorkOrderAdmin.save_related`, after its inlines are saved. The admin shows the field read-only, so it can no longer drift from the hours rows; before that, an hours row added there without ticking the person left the job off their Souhrn. Migration `0012_derive_collaborators` rebuilt the field on every existing job.
- **`StockMovement` and `MachineRefuel` are not in the admin index.** They are edited as inlines of `WorkOrderAdmin` and `RefuellingAdmin`, so everything about an entry is edited in one place.
- **A line item's sign matches its type**, also in the admin, where the signed number is typed directly: `MovementAdminForm` refuses a consumed row that isn't negative and a produced row that isn't positive. Materiál sums the signed quantities, and `job_edit` reads the typed amount back with `abs()`, so a wrong sign would skew the one and be silently flipped by the other.
- **`Machine` stores no totals.** Every figure on Stroje is an annotation over approved rows.

**Four numbers, all independent.** Never derive one from another:

| Number | What it is |
|---|---|
| `WorkerHours.hours` | labour hours a person typed |
| `MachineUsage.hours` | meter reading |
| `MachineUsage.tons` | throughput of that one machine |
| `MachineRefuel.litres` | fuel |

Machine tonnage is **not** part of the mass balance. Chained machines each process the same material, so the machine rows add up to a multiple of the job's total.

Fuel is not part of a job. Refuelling happens on its own schedule, often for several machines at once and from a known tank or station, so it is its own entry (`Refuelling`) with its own review. It never touches the mass balance or a job's fields.

## Recording a job

`transform_create` (Zpracování, the landing page) collects everything in one form and writes it in one `transaction.atomic()`. Nothing is written unless every form validates and the mass balance holds.

### Mass balance

A job needs **at least one consumed row and one produced row, and their totals must be exactly equal.** The comparison is of totals, not row against row, because one input is normally crushed into several fractions. Equality is exact `Decimal` (`5.00` equals `5`; `5.01` does not), and the form accepts two decimals.

The check needs no database state, so it runs before the transaction, as the job kind's page-level rule (`JobKind.page_errors`). The error message localises its totals (`9,5`, not `9.5`).

The admin does **not** check the balance, on purpose. It is the back office's way around the rule (an old job, a correction in two steps), and the check would span two inlines, which Django's admin has no clean place to report. Everything else about a line item is still held to the job form's rules there (number rules, sign). A job saved unbalanced in the admin is balanced again by its next correction on `job_edit`, which refuses to save it otherwise.

### Required fields

„Lokace", „Popis" and „Moje hodiny" are required on the form itself (`WorkOrderForm`). Every job records work, so there is no exemption. When a job field is missing and the rows are valid, the balance is still checked, so both errors show at once.

### One row per thing

Each section may name a material, machine or person **once**. Two rows for the same thing are a quantity that should have been typed once, and they would double-count in reports. The rule is per section, so one material may be both consumed and produced.

`UniqueChoiceFormSet` does two things. Its `unique_field` names the one picker per row the rule is about; `job_row_formset` sets it, and the error text, from the section's `picker` and `duplicate_error` (`workorders/sections.py`):

- **`clean()`** refuses a repeat, with the error on the repeated row.
- **`_hide_taken_choices()`** removes other rows' picks from each dropdown, on **unbound** formsets only. On a bound one, a duplicate would fail as „Vyberte platnou možnost." instead of the real message. Each row keeps its own pick.

Server-rendered rows have the taken options removed from the DOM, so freeing one up can't bring it back. Rows added by `job_rows.js` carry the full catalog and hide options live. The asymmetry is harmless; removing the server-side narrowing would lose the feature for anyone without the script.

### Text fields

| Field | Shape | Where it shows |
|---|---|---|
| `description` („Popis") | required one-liner, `DESCRIPTION_MAX_LENGTH` = 40 | the „Zakázka" column on four reports, and the Materiál detail CSV |
| `notes` („Poznámky") | optional textarea, `NOTES_MAX_LENGTH` = 2000 | `job_detail` only, through `linebreaksbr` |

Both caps are tighter than the model, which needs no migration. `WorkOrderAdminForm` repeats the description cap; otherwise a longer value saved in the admin would be refused next time on `job_edit`. Old rows may have an empty description, which renders as „—".

### Number limits

The number columns are `decimal(12, 2)`, except the line items' `quantity`, which is `decimal(12, 3)`; the forms take 2 places for both. A form field wider than its column turns a large value into an unhandled `numeric field overflow` 500. So every number box has a `max_value`, rendered as the input's `max`:

| Constant | Limit | Boxes |
|---|---|---|
| `WORKER_HOURS_MAX` | 24 | „Moje hodiny" and collaborator hours (a job is one day) |
| `METER_READING_MAX` | 99 999 | „Stav motohodin" |
| `TONS_MAX` | 99 999 | material quantity and machine tonnage |
| `LITRES_MAX` | 2 000 | „Natankováno" on the Tankování form |

The limits are whole numbers because Django's „menší nebo rovna …" message prints the limit unlocalised. `ValueLimitTests` covers this.

The admin inlines follow the same rules: `CappedInline` in `workorders/admin.py` reads each box's limits, step and decimal places off the entry form's own field (signed for line items, so their bounds cap the size either way). Without that, a value saved there, such as 1,25 worker hours or a 3-decimal quantity, was refused the next time the entry was opened on `job_edit` or `refuel_edit`. Decimal places are counted without trailing zeros, since the admin re-posts a stored 2 as 2.00. `AdminNumberRulesTests` covers this.

### The machine row

The *Použité stroje* row has three fields: stroj, motohodiny, tuny. Only the machine is required, so `MachineUsageForm` overrides `check_row` instead of following `RowForm`'s all-or-nothing rule:

| Row | Result |
|---|---|
| all blank | nothing |
| machine, with or without hours/tons | a `MachineUsage` (blank numbers unknown) |
| a number with no machine | refused |

A typed `0` in either box counts as blank (`_zero_is_blank`). A stored `0` would read as "ran for nothing".

### Location

`WorkOrder.location` points to a `Location` catalog entry. It is one per job, required on the form, nullable (jobs from before the column, and the few fuel-only jobs with photos that migration `0010` kept, have none) and `PROTECT`ed. It is a **label**: nothing is summed or refused per location.

It is shown and filtered on Přehled and Materiál only, plus `job_detail` and the Materiál detail CSV. On the job form it is a plain `<select>`, not a searchable one; the filters' „Lokace" is searchable like every filter catalog picker.

### Dates

`performed_on` is the day the work was done, and `created_at` is when it was typed in. The field is required and defaults to today (`initial=timezone.localdate`); empty or future dates are refused.

- **The widget needs `format='%Y-%m-%d'`.** Without it, the `cs` locale renders `02.09.2026`, which `<input type="date">` shows as blank.
- **Every report filters, sorts and displays by `performed_on`.** Lists order by `['-performed_on', '-created_at']`, both in the views and in `WorkOrder.Meta`. Row-level pages filter on `work_order__performed_on`.
- **`my_jobs` is the exception**, ordered by `-created_at`. It is a list of recent submissions, so a job just back-dated to last month must appear at the top.

### Photos

`JobPhoto` rows are optional evidence. No report, filter or export reads them, and they appear only on `job_detail` (and `job_edit`), as „Fotka 1", „Fotka 2", … links and, on desktop, in a pinned panel.

- **Never a link to the file.** The bare file is a page with no app chrome, and an installed app has no address bar (and an iPhone no back gesture), so it was a dead end.
- **Phones: `job_photo`.** `/jobs/<pk>/fotky/<n>/` renders the one photo inside `base.html`, with „← Zpět na zpracování" and „Předchozí fotka" / „Další fotka" buttons. `n` is the 1-based position the job pages label it with; one the job doesn't have is a 404.
- **Desktop: the photo panel.** From 900px, `job_detail` and `job_edit` with photos pin `_photo_panel.html` at the right (`{% block aside %}`, `main.with-photo-panel`), so a reviewer checks the entry against its photos side by side. It holds every photo as a `#fotka-<n>` section with `loading="lazy"`; CSS shows the first, or whichever is the URL's `:target`, and the buttons are anchor links. That switches photos without a script and without a reload, which on `job_edit` would throw away what the manager has typed. The panel is `position: fixed`, not `sticky`: a jump to a sticky element scrolls the page back to it. Each „Fotka n" is rendered twice (`_photo_links.html`), a `job_photo` link for phones and a `#fotka-<n>` link for desktop, one hidden per width.
- **Fixed-height frame, full size on tap.** Both viewers put the photo in `.photo-frame`, a fixed-height box with `object-fit: contain`, so the buttons don't move between photos. A lone button keeps its half (a two-column grid). Tapping the photo opens `_photo_full.html`, a full-screen overlay at natural size, shown while it is the `:target` (`#fotka-<n>-plna`) and closed by „Zavřít".

- **Always added, never replaced.** Every upload, on a new job or on `job_edit`, becomes a new row. A photo goes only via a ticked „Odebrat" box on `job_edit`, or with its job.
- **Shrunk before storing**, because the disk is 20 GB and a phone photo is 2–6 MB. `clean_photo_upload` checks the extension (`PHOTO_EXTENSIONS`) and `PHOTO_MAX_BYTES` (10 MB), then `photos.shrink_photo` takes over:
  - decodes with Pillow plus `pillow-heif` (iPhone HEIC);
  - applies EXIF orientation;
  - fits within 1600 px;
  - re-encodes as JPEG quality 80, which also drops EXIF and GPS.

  An undecodable file is a field error naming the file.
- **Checked together first.** `WorkOrderForm._clean_photos` checks the count (stored minus removed plus new, at most `PHOTO_MAX_COUNT`) and the total (`PHOTO_MAX_TOTAL_BYTES`, 20 MB) before decoding anything. The 20 MB sits below the `Caddyfile`'s 25 MB `request_body` cap, so a refused batch gets a Czech error instead of a 413.
- **The admin goes through the same check** (`JobPhotoForm`). `JobPhotoInline.max_num` repeats the count.
- **Storage.** A `FileField`, not an `ImageField`, since the form already decodes. Files are named with a uuid under `job_photos/<year>/<month>/`, by upload month.
- **Never public.** `MEDIA_URL` routes to `protected_media`, open to managers and admins, and to a worker only for a photo of their own pending job (`JobKind.may_edit`, since `job_edit` shows it to them; `job_photo` follows the same rule). Anything else, a missing file included, is a 403 for a worker. Neither whitenoise nor Caddy serves `MEDIA_ROOT`.
- **Two inputs.** `photo` (`accept="image/*"`, `multiple`) opens the gallery. `camera_photo` (`capture="environment"`) opens the camera; Chrome and Opera on Android offer no camera from a bare `accept` input, and `capture` removes the gallery. `clean()` merges the two into one list.
- **`enctype="multipart/form-data"` is on each caller's `<form>`.** Without it the browser posts only the file name.
- **File inputs lose their picks on every re-render** (an error, or a no-JS row button). That is why the field renders last, with a hint. Stored photos survive, as `remove_photos` checkboxes.
- **Deleting files.** A `post_delete` receiver on `JobPhoto` deletes the file via `transaction.on_commit`. That covers every way a row goes. The one case it can't see, an admin inline swapping the file on a surviving row, is handled in `WorkOrderAdmin.save_formset`. Tests need `captureOnCommitCallbacks`.

`JobPhotoTests` covers all of this.

## Recording a refuelling

`refuel_create` (Tankování, the `REFUELLING` kind in `workorders/kinds.py`) takes optional notes („Poznámky"), the date („Datum provedení", the same `EntryForm` fields and rules as the job's) and one section, *Tankované stroje* (`REFUEL_SECTIONS`). Each row is stroj, zdroj, litry: a machine and litres, or blank; the source is optional (`RefuelRowForm.check_row`). At least one row is needed (`RefuellingKind.page_errors`); like the mass balance, that shows beside any field error. It is written in one `transaction.atomic()`.

- **„Zdroj" is a catalog**, `machines.FuelSource` (name, `is_active`), managed in the admin exactly like `Location`: retired with `is_active=False`, protected from deletion. It has no balance; nothing is summed or refused per source.
- **One row per machine** (the section's `picker`). One source may feed several machines. A machine filled from two sources is two refuellings.
- **`LITRES_MAX`** caps the litres; the minimum is 0,01, since a fill-up of nothing is not a fill-up.
- **The form machinery is the job form's.** `EntryPage` (`workorders/entry.py`) builds both pages, so the row buttons, the unbound rebuild, the error banner and the row scripts behave the same. There are no photos and no „Zapsat za".

`RefuellingFormTests` covers this.

**Migration.** Fill-ups used to be rows of a job. Migration `0010_move_fill_ups` gave every job's fill-ups a refuelling with the job's date, author and review state. A fuel-only job (fill-ups and nothing else) was then empty, so it was deleted, with its description and notes carried into the refuelling's notes. The exception is a fuel-only job with photos, which was kept so the photos survive. A job that also recorded work kept everything else, and its refuelling's notes say „Převedeno ze zpracování #N". Migrated fill-ups have no source.

## Review

`WorkOrder.status` and `Refuelling.status` are both `ReviewStatus`: `PENDING` or `APPROVED`, with `reviewed_at` and `reviewed_by`.

**An entry counts only once approved.** Souhrn, Stroje and Materiál report approved jobs and refuellings only. A worker's submission is saved `PENDING`; a manager's or admin's own is saved `APPROVED` with themselves as reviewer, since there's nobody above them (`_review_on_submit`, applied by `Kind.save` on create).

The review pages under `/jobs/` and `/refuels/` are all `role_required(MANAGER, ADMIN)` and offer three actions: **approve, edit, delete**. Approve and edit are the generic `entry_approve` and `entry_edit`, with `_approve` shared; delete stays per kind, since its confirmation page differs. An entry is never handed back to its author, and editing does not approve. The one exception to the gate is `job_edit` for a job's own author while it is pending (below).

**An approval is of the version the reviewer read.** Since an author can edit a pending job, a manager could otherwise approve a version they never saw: open the detail, the author corrects it, click „Schválit". So both entries carry a `revision`, raised by every edit (`Kind.save`, and `save_model` in `WorkOrderAdmin` and `RefuellingAdmin`). The detail page posts the revision it rendered, and `_approve` approves in one conditional `UPDATE … WHERE pk, revision, status = PENDING`; nothing approved means the manager gets `changed_message` and the fresh page. A missing or unparsable revision is refused the same way, and approving an already-approved entry changes nothing. The other order is covered by `Kind.save`: an edit takes `select_for_update` on the entry and asks `may_edit` again, so an author's save that started before an approval is refused once it commits. Both are in the database, so no `TransactionTestCase` is needed. `StaleApprovalTests` covers this. Přehled links to the refuelling list („Přehled tankování") with its pending count, and Stroje's „Detail tankování" links each fill-up to its refuelling.

### What a worker sees

A pending job is invisible in every report, so `my_jobs` and the pending banner below are the only feedback. `my_jobs` sits at the top of Souhrn and shows the worker's last `MY_JOBS_LIMIT` (5) submissions with a status badge and their own hours.

- It is scoped by `created_by` only. Being named on someone else's job is not recording one.
- It ignores the filter form, which scopes the approved-hours report.
- It is empty for managers, who have Přehled.

Above the Zpracování form, `pending_jobs` (`_my_pending_jobs`, from `JobKind.extra_context`) links every job of the user's that is still `PENDING`, oldest first, to `job_edit`. **The author may correct a pending job** until it is approved: `entry_edit` asks `Kind.may_edit`, which lets a reviewer edit anything and, for a kind with `author_edits_pending` (only `JOB`), the job's `created_by` while it is pending. Being a collaborator is not enough. The edit is the reviewer's edit (same kind, mass balance, no „Zapsat za"), except that it returns to the form rather than to `job_detail`, which stays a reviewer's page. Approval closes it again with a 403. `PendingJobEditTests` covers this.

Refuellings get the same thing on their own page: `my_refuellings` (`_my_recent_refuellings`) lists a worker's last `MY_JOBS_LIMIT` refuellings under the Tankování form.

### Recording for someone else

Managers and admins get an `author` field („Zapsat za", default „Za sebe"). A worker's form doesn't have it at all.

- With an author set, the job, its hours and its line items belong to the author, and „Moje hodiny" is relabelled „Odpracované hodiny".
- **Approval follows the submitter**, so the job is `APPROVED` with `reviewed_by` = the manager.
- `JobKind.author` reads the author from the POST (`_submitted_author`) before any formset is built, because the author decides who may be a collaborator.

`collaborator_queryset(user, viewer)` takes two people:

| Argument | Meaning |
|---|---|
| `user` | the author, who is excluded from the list |
| `viewer` | whoever fills the form in; a plain worker may name only workers |

### Editing

`job_edit` goes through the same `JOB` kind as the submission (`page`, `is_valid`, `save`), so a correction is mass-balanced like the original. Each section reads its own rows off the job (`Section.recorded_rows`), and those same rows decide which retired records stay pickable, so the pre-fill and `keep` can't disagree.

- Rows are written as the **author**.
- The collaborator list is built from (author, editing manager).
- The hours label reads „Hodiny – <author>".

**Retired records.** Row pickers show active catalog entries only. On `job_edit` that would be a data-loss bug: a picker missing the stored value renders the row blank, and saving drops it. So each section derives `keep` from the rows it reads off the job (`Section.row_form_kwargs` over `recorded_rows`), and `_offer_recorded` adds them back. `keep_location` does the same for the location. Only what this job names comes back. `RetiredCatalogOnEditTests` covers this.

`refuel_edit` gets the same from `RefuelSection`, for its machines (`keep`) and sources (`keep_source`). `RefuellingReviewTests` covers it.

## The job form

`templates/workorders/_job_form_fields.html` is the whole form body: the job's fields plus the four sections from `JOB_SECTIONS` (workers, consumed, produced, machines). Both `transform_form.html` and `job_edit.html` include it, so a new field lands on both pages. The section loop itself is `_row_sections.html`, which the refuelling form's `_refuel_form_fields.html` includes too.

The callers keep only the `<form>` tag (with `enctype`), the CSRF token, the heading, the submit button and the cancel link. „Zapsat za" renders only when the form has it.

### One form, one entry

A phone on a weak signal can save an entry and never receive the answer, so the person sends it again. One worker's job was saved 12 times in 8 minutes, most likely this way. So `transform_form.html` and `refuel_form.html` render a hidden `submission_token`, a fresh UUID per form, stored in a unique column on `WorkOrder` and `Refuelling`.

- **A later copy** finds its token in `Kind.already_saved`, before validation, and redirects with the kind's `already_saved_message`. An error on the copy would suggest the first send had failed.
- **Two copies in flight** both pass that check. `Kind._create_once` lets the unique column decide: the second waits for the first to commit and is then refused, inside a savepoint.
- **Not a form field.** A bad value on a hidden input would be an error with nowhere to render. A missing or unreadable token saves unprotected, so a form opened before a deploy keeps its job.
- **Same token until saved.** Row buttons and refused submissions render the posted token again, since nothing was saved. A fresh form gets a new one.
- **Back and edit.** Going Back to a saved form and changing it to record other work counts as a repeat; the message says nothing was saved. The edit pages have no token: a repeated edit rewrites the same rows, though it can add its new photos twice.

`SubmissionTokenTests` and `ConcurrentSubmissionTests` cover this.

### Errors must always render

Nothing is written unless all five forms validate. An error with nowhere to render looks like a button that did nothing.

- Row errors go through `_row_errors.html`, which labels each field error because the row has no visible labels.
- Sections render `non_form_errors`.
- The job form renders every field's errors.
- `RowForm.clean()` returns early if a field already failed, so „Vyplňte materiál i množství…" never covers the real error.
- One red banner tops any refused submission (`EntryPage.is_valid`, worded by `_form_error_summary`). It reads „Vyplňte prosím všechna povinná pole." if any error is `code='required'`, otherwise a generic line. There is no banner for a balance error alone or for a row button.

`ErrorBannerTests` covers this.

### Resizing a section (server)

Each section has „+ další řádek" (`add_<prefix>`) and „− odebrat řádek" (`remove_<prefix>`), both ordinary submit buttons. `EntryPage` (built by `Kind.page`) checks `_pressed_row_button` before treating the POST as a submission. It then rebuilds every form **unbound** from the raw POST, with that section one row bigger or smaller. Unbound means no "required" errors and no balance check on a form still being filled in.

- **Remove takes the last row**, the one add appends.
- **Bounds.** Sections stay between `MIN_ROWS_PER_SECTION` (1) and `MAX_ROWS_PER_SECTION`. `TOTAL_FORMS` comes straight from the POST, so it is parsed defensively and clamped.
- **The remove button** is rendered with `hidden` at the floor, so the script can unhide it. That needs `button[hidden] { display: none }` in `app.css`.
- **Both buttons carry `formnovalidate`**, or the browser blocks the submit on required fields.
- **`job_row_formset` builds a class per call**, because `extra` is a class attribute.
- **Each `<form>` starts with a `disabled hidden` submit.** Enter in a field presses a form's first submit button, and does nothing while that one is disabled. So Enter neither saves nor adds a row; only pressing the real button saves. This is plain HTML and needs no script (`EnterKeyTests`). One exception: Chromium's date box skips a disabled button and presses the next one, „+ další řádek". `job_rows.js` cancels that Enter; with scripts blocked it adds a row through the server and still saves nothing.

`RowButtonTests` covers this.

### Summing the outputs into the input (server)

A screening job takes one input material and splits it into several outputs, and only the outputs get weighed. So Spotřebováno has a third button, „= součet výstupů" (`sum_consumed`), which fills its row's quantity with the total of the Vyrobeno quantities. The job still has to balance on save; the button just saves the arithmetic.

- **Declared on the section.** `Section.sum_from` names the source section and `sum_field` the field summed and filled. Only Spotřebováno sets them, so the refuelling form has no such button.
- **Same path as the row buttons.** It is a `formnovalidate` submit. `EntryPage` checks `_pressed_sum_button` and rebuilds every form unbound from the POST, with `_summed_rows` filling the section's row. Nothing is saved and nothing is validated.
- **Only for a single row.** With more consumed rows there is nothing sensible to fill, so the server leaves them alone and the template renders the button `hidden`.
- **Lenient input.** Blank or unparsable outputs, and any larger than the box being filled accepts, are skipped, since the real submission reports them. The tonnage mirror skips the same ones. If nothing is typed, the row keeps what it had. A typed consumed amount is replaced. The total is written with `format(..., 'f')`, so `<input type="number">` never gets an exponent.

`SumButtonTests` covers this.

### Tonnage follows the consumed total

The machines usually process exactly what the job consumed, so each Použité stroje row's „Tuny" is filled with the Spotřebováno total by default. It is a default, not a derivation: the user can type over it, and `MachineUsage.tons` stays its own number on save.

- **Declared on the section.** `Section.mirror_from` names the source section, `mirror_source` the field summed there and `mirror_field` the field filled. Only Použité stroje sets them.
- **Only rows naming a machine.** A tonnage with no machine is refused (`check_row`), so a spare row is never filled.
- **Server: on every rebuild.** Any row or sum button rebuilds the forms unbound, and `_mirrored_rows` fills each blank tonnage from the rebuilt consumed rows (after the sum, so a summed row counts). A typed value is kept. A real submission is never filled in: a blank box stays unknown.
- **Script: live.** `job_rows.js` keeps a box in step while it is blank or still holds the last total it copied in; anything else counts as typed. Picking a machine fills its blank box, and clearing the machine empties a box that held only the total.

`TonnageMirrorTests` covers the server path.

### The four scripts

`job_rows.js`, `searchable_select.js` and `submit_feedback.js` come with `_row_sections.html`, so they also run on the refuelling form; `photo_picker.js` is the job form's alone. `searchable_select.js` is also loaded by `_filter_card.html` (see below). All four are **progressive enhancement**. The test suite has no browser, so the server path must be complete by itself, and with any script blocked the form still works. Each script builds no markup of its own and reads everything off the server-rendered page. The tests cover the contract they read, not their behaviour.

**`static/js/job_rows.js`** resizes sections in the DOM. A new row is the section's `<template>` (Django's `formset.empty_form`) with `__prefix__` replaced, plus a `TOTAL_FORMS` increment.

- `empty_form` gets the formset's `form_kwargs` (collaborator scope, `keep`) and is not narrowed by `_hide_taken_choices`; the script hides taken options live.
- It keeps four agreements with the server:
  - remove takes the last row;
  - the bounds are read from `data-min-rows`/`data-max-rows`;
  - each row and its errors share a `.row-block`;
  - duplicates are only hidden or disabled, and only in the picker named by the section's `data-unique-field` (a refuel row's „Zdroj" is left alone).
- It also handles „= součet výstupů": it sums `data-sum-field` across the `data-sum-from` section, in hundredths so float error never shows, and hides the button unless the section has exactly one row.
- It keeps machine tonnage in step with the consumed total: `data-mirror-field` on each row naming a machine follows the `data-mirror-source` total of the `data-mirror-from` section (see above).

Tests: `RowTemplateTests`.

**`static/js/searchable_select.js`** puts a type-to-filter box in front of every `<select>` in a row: one per row on the job form, two (stroj and zdroj) on the refuelling form. Each one's `empty_label` is a bare noun, which becomes the placeholder.

It also does the same for every report filter's catalog picker (stroj, materiál, lokace, pracovník, vytvořil). `DateRangeFilterForm.__init__` marks each `ModelChoiceField` with `data-searchable`, so a new filter's catalog picker gets a box with no further work, and the short fixed lists („Stav", „Druh pohybu") stay plain selects. There the `empty_label` is an "all" phrase, so an emptied box means "all". Picking only fills the field; the filter is still sent with „Filtrovat" or Enter. The field's `<label>` is moved onto the box.

- The `<select>` keeps its name and value and is still what gets posted (`hidden` is not `disabled`).
- The box has an `id` but no `name`, and a 40-character client-side cap (`SEARCH_MAX_LENGTH`).
- Options are re-read every time the list opens, so it agrees with `_hide_taken_choices` and `job_rows.js` for free. A pick dispatches `change`.
- Matching is case- and diacritic-insensitive („ster" finds „Štěrk").
- New rows are found with a `MutationObserver`, so neither script depends on the other.
- Enter picks when the list is open. When it is closed, Enter does what it does in any other field: nothing on an entry form (its disabled first submit), and it sends a filter.

Tests: `SearchablePickerTests`, including the three `.combo` CSS rules, and `SearchableFilterTests` for the filter cards.

**`static/js/photo_picker.js`** hides the two photo inputs behind one „Přidat fotku" button whose menu calls `click()` on one or the other.

- A file input holds one pick. So after each pick the filled input moves, hidden and without its `id`, into a list entry, and an empty clone takes its place.
- Every input keeps its `name`, so every pick is posted; „Odebrat" removes an entry with its input.
- The button, menu and entry come from `<template data-photo-picker>` / `<template data-photo-entry>`, and every button in them is `type="button"`.
- It doesn't touch stored photos and doesn't count against `PHOTO_MAX_COUNT`.
- `app.css` needs `.photo-field [hidden] { display: none }`.

Tests: `PhotoPickerTests`.

**`static/js/submit_feedback.js`** changes the save button to its `data-sending-text` („Odesílám…") and disables it while the form is sent.

- Only the unnamed save button carries the attribute. A row button's `name` is how the server tells it from a save, and disabling a button takes its name out of the POST.
- The button comes back after `RETRY_AFTER_MS` (30 s), since a response can be lost and sending again is safe, and on `pageshow`, since Back can restore the page mid-send.
- It doesn't stop duplicates; `submission_token` does (see above).

Tests: `SubmitFeedbackTests`.

## Installing the app (VyrobaPK)

The site installs on a phone's home screen as **VyrobaPK**: Chrome's „Nainstalovat aplikaci", or Safari's Share → „Přidat na plochu". It is the same site, opened full-screen.

`workorders/pwa.py` serves three public URLs:

| URL | What |
|---|---|
| `/manifest.webmanifest` | A template, so the icon URLs go through `{% static %}` and are hashed in production |
| `/sw.js` | The service worker, also a template. It must sit at the root to control the whole site |
| `/offline/` | The page shown when a page load fails |

`base.html` links the manifest and loads `static/js/pwa.js`, which registers the worker from its own `data-service-worker` attribute.

**The worker does one thing:** it answers a failed navigation with the cached offline page, with network-first fallbacks for that page's CSS and logo. It caches no other page, ignores non-GET requests and queues nothing. Offline submission would be script-only behaviour, and a project of its own.

- **The offline page is cached anonymously** (`credentials: 'omit'`): no nav, no user, no CSRF token.
- **It updates itself.** `service_worker` embeds a hash of the cached URLs and of the offline page's markup, so changing either ships a new worker.

The icons are the stone mark from `logo.png` on white, at 192 and 512 px, plus a maskable 512 px version with the mark inside the 80 % safe zone. The manifest's `theme_color` matches the light `theme-color` meta, kept in step by hand.

Service workers need HTTPS or `localhost`. To test on Android against the dev server: `adb reverse tcp:8000 tcp:8000`, then open `http://localhost:8000`. The Claude desktop browser pane refuses service workers. `PwaTests` covers the contract.

## Reports

Souhrn, Stroje and Materiál share one shape: a filter, a summary table, and the detail rows the summary is made of. One dataset at two zoom levels, under one filter. Every summary is built from the filtered rows (`<rel>__in=rows.values('pk')`), so the two tables can't disagree.

**Tables start short.** Every report table, and the Přehled and Přehled tankování lists, shows its first `PREVIEW_ROWS` (5) rows, so a phone gets all the cards on one screen. Above each table, „Zobrazeno n z m záznamů" (`_shown_count.html`) says how much of it is showing. Below a cut table, „Zobrazit více (n)" (`_show_more.html`) shows `MORE_ROWS` (50) more, or however many are left, on the same page; once it has grown, „Zobrazit méně" cuts it back. There is no pagination: page two of the same report looked like a different set of tables.

- It is a plain link, not a script, like the date presets. It counts its clicks in `?vice_<key>=` (`MORE_PARAM_PREFIX`), keeps every other parameter (filters, other tables' counts), and ends in `#tabulka-<key>` so the page lands back on that card.
- The count is untrusted: unparsable or negative is 0, and it is capped at the clicks it takes to show every row.
- „Zobrazit méně" removes only its own `vice_<key>`. It shows only once the table has grown.
- `_previews(request, key=rows, …)` builds `tables` in the context; each entry has `rows`, `shown`, `total`, `more`, `can_collapse`, `more_querystring`, `collapse_querystring` and `anchor`. A queryset is counted with `count()` and sliced, so a long detail table is never loaded whole. Templates loop over `tables.<key>.rows`. The raw context (`machines`, `summary`, `rows`, …) holds every row.
- Submitting the filter form, or a quick date range, drops the counts, so a new filter starts short.
- **Exports are unaffected**: they never read the counts (`querystring` leaves them out) and always hold every filtered row.

### Stroje

`machine_dashboard` (manager only) has two summary/detail pairs: usage and fuel.

**Every active machine is listed**, even at zero, so a machine at `0 h` answers "what ran last week". Naming a machine in the filter narrows the table to it, and an invalid filter shows nothing.

**Motohodiny are meter readings**, so they are never summed:

- **„Stav motohodin"** is `Max` of the filtered readings: where the meter stood at the end of the range.
- **„Hodin na zakázce"** is each row's `run_hours`, from `_with_run_hours`: its reading minus that machine's previous approved reading.
- **„Hodin za období"** sums the known `run_hours`, and that is what „Cena za hodiny" prices.

Three rules apply to the calculation (`MachineReadingTests`):

- "Previous" means the next lower reading, tie-broken on pk, not the previous date. The meter only counts up, and jobs arrive late or back-dated. Nothing is stored, so every render recomputes.
- The baseline is every approved row of that machine, not just the filtered ones.
- A machine's first reading, or a blank one, has no run time (`None`).

**Money.** `hourly_rate` (Kč/hod) and `rate_per_ton` (Kč/t) price three columns, computed per row by `_machine_costs`. That is why `MachineReport.summary` is a list.

| Column | Value |
|---|---|
| Cena za hodiny | hours run × `hourly_rate` |
| Cena za tuny | tonnage × `rate_per_ton` |
| Celkem | the sum of the sides the machine is priced on |

The distinction throughout is unknown versus zero:

- **An unset rate means "not priced that way", not free.** That side shows „—" and stays out of „Celkem".
- **A priced machine with no rows costs `0,00`.** A machine with rows but no known run time has an unknown cost. `filtered_usages` tells the two cases apart.
- **„Celkem" is unknown if any priced side is.** Half a bill is worse than none.
- `Sum` skips NULLs, so all-unknown tonnage is „—", never `0 t`.

**Fuel.** The *Tankování* card (`MachineReport.fuel_summary`) shows litres and fill-up count per machine from approved refuellings, under the same filter and with the same two listing rules. `RefuelFilterForm` is `MachineFilterForm` with its date and author read off the refuelling. Its zeros are real (`Coalesce`), so it stays a queryset. „Detail tankování" shows each fill-up's source and links to its refuelling.

The two detail tables grow independently: each has its own `vice_<key>`, and its link keeps the other's. `MachineRefuelReportTests` covers this.

„Detail používání strojů" opens with the job's ID (linked to `job_detail` on the page, as on „Detail položek") and names the job's author („Kým") and its `collaborators` („Spolupracovníci", usernames in alphabetical order, „—" for none; a blank cell in the export). `MachineReport.usages` prefetches them, so the column costs one query, not one per row. The „Kým" filter still matches the author only.

### Materiál

`material_dashboard` (manager only) is the only page that reads line items across jobs: "how much 8/16 did we make last month?"

| Column | Annotation |
|---|---|
| Spotřebováno | `Abs(Sum(...))` of consumed rows |
| Vyrobeno | `Sum(...)` of produced rows |
| Rozdíl | `Coalesce(Sum(...), 0)` of all rows; signed storage makes this the net |

Zeros are real here (`0,00 t`). Every active material is listed, and naming one narrows the table. `MaterialFilterForm` offers retired materials and locations, so their history stays reachable. It has `location` but no `created_by`.

„Druh pohybu" (`movement_type`: Spotřeba, Výroba) narrows **Detail položek and its CSV only**, through `MaterialFilterForm.detail_rows`; it is not in `lookups`, so the summary ignores it. That is the one exception to "every summary is built from the filtered rows": the summary already shows each direction in its own column, and narrowing it would zero one column and make „Rozdíl" meaningless. An unknown value is an invalid filter like any other, so both tables show nothing.

### Souhrn

`time_worked` (any logged-in user; the nav says „Souhrn", the URL is still `/hours/`) has two halves with opposite scoping.

**Odpracované hodiny** and **Detail zakázek** are labour. `time_worked` `WorkerHours.hours` per person. It re-queries the scoped jobs by `pk__in` before aggregating, because the collaborator join would otherwise multiply the `Sum`.

A worker sees only their own row, scoped twice: the queryset through `participation_filter`, and then the summary's `WorkerHours` limited to `request.user` before they are summed (`HoursReport.subject`). That second cut stops a collaborated job from showing the creator's hours. A manager who picks a „Pracovník" gets the same cut for that person: the filter narrows the jobs to theirs, and the summary to their row alone, while the job list below still shows each whole job. These hours have no fixed relationship to the motohodiny on Stroje.

Both tables also carry **„Spotřebováno (t)"**, the job's consumed line items (shown positive). On Detail zakázek it is each job's total, a `Subquery` (`HoursReport.detail`), because joining the line items beside the hours rows would multiply both sums. On Odpracované hodiny it is the sum of those totals over the jobs the person has hours on (`_consumed_per_job`): every participant is credited the job's whole tonnage, not a share, so the column doesn't add up across people. A job with no consumed rows counts as 0. It is not `MachineUsage.tons` and not the mass balance; it is just the Spotřebováno side of the job.

**Stroje** and **Tankování** (`_fleet_totals`, workers only) are the fleet's totals, so a worker can see how many tonnes and hours the machines did in a period. They are **deliberately not scoped to the worker**: every approved job and refuelling counts. They read a `MachineReport` built from the page's dates, so the numbers equal Stroje's, but show only „Hodin za období" and „Tun" (no reading, rates or prices), and the fuel summary without its detail. Only the page's `date_from`/`date_to` reach them; a hand-typed `?machine=` or `?created_by=` is ignored. They have no CSV export. Managers and admins don't get them (`fleet` is `None`), because Stroje already shows the same and more.

### CSV exports

| Export | URL name | Built from |
|---|---|---|
| Souhrn „Odpracované hodiny" | `time_worked_export` | `HoursReport.summary` |
| Souhrn „Detail zakázek" | `time_worked_detail_export` | `HoursReport.detail` |
| Stroje „Stav strojů" | `machine_dashboard_export` | `MachineReport.summary` |
| Stroje „Tankování" | `machine_refuel_export` | `MachineReport.fuel_summary` |
| Stroje „Detail tankování" | `machine_refuel_detail_export` | `MachineReport.fill_ups` |
| Stroje „Detail používání strojů" | `machine_usage_detail_export` | `MachineReport.usages` |
| Materiál „Souhrn materiálů" | `material_dashboard_export` | `MaterialReport.summary` |
| Materiál „Detail položek" | `material_detail_export` | `MaterialReport.detail_rows` |

How the exports behave:

- **Same report as the page, same querystring.** Each report page has one report class (`MachineReport`, `MaterialReport`, `HoursReport` in `reports.py`), built from the filter data, that owns the approved-only rule, the filter, the invalid-filter rule and every summary and detail table. The page and its exports read the same properties, so the file is the table that was on screen: pending jobs excluded, and an invalid filter gives a header-only file. `HoursReport` takes the user too, so a worker's export is scoped exactly like their page.
- **Same gate as the page.** `time_worked_export` and `time_worked_detail_export` are `login_required`; the rest are manager only.
- **Detail exports hold every filtered row, not the current page.** Line items and fill-ups get reconciled against delivery notes and fuel receipts; usage rows carry the run time per job. A usage row's „Hodin na zakázce" is `_with_run_hours` over the unfiltered baseline, exactly as on the page.
- **Line items carry their job's ID.** „Detail položek" starts with an „ID" column (`work_order_id`, a `#n` link to `job_detail` on the page, the bare number in the file), since two jobs can share a date, description and author. A „Kód (SKU)" column (`material.sku`) sits before „Materiál", on the page and in the file. Souhrn's „Detail zakázek" file starts with the same „ID"; its „Pracovníci" cell lists each person with their hours, as on the page.
- **Format.** `_csv_response` writes `;`-delimited rows behind a UTF-8 BOM, because Excel under `cs` splits on `;` and needs the BOM for „Š". Numbers go through `number_format` (`12,50`). Unknowns are blank cells (`_csv_number`), never `—`, which would break a `SUM`. Dates are ISO. No openpyxl.

`TableExportTests` covers this.

## Pages and URLs

All URLs are in `workorders/urls.py`, mounted at the root. Login and password change are Django's generic views in `config/urls.py`.

| URL | Name | What |
|---|---|---|
| `/` | `transform_create` | Zpracování: the job form and landing page |
| `/hours/` | `time_worked` | Souhrn |
| `/machines/` | `machine_dashboard` | Stroje |
| `/materials/` | `material_dashboard` | Materiál |
| `/jobs/` | `job_dashboard` | Přehled: every job, pending ones highlighted |
| `/jobs/<pk>/` | `job_detail` | One job, with review actions |
| `/jobs/<pk>/fotky/<n>/` | `job_photo` | „Fotka n" of the job, with back and previous/next buttons (the phone viewer) |
| `/jobs/<pk>/upravit/` | `job_edit` | Correct a job |
| `/jobs/<pk>/schvalit/` | `job_approve` | POST only |
| `/jobs/<pk>/smazat/` | `job_delete` | GET confirms, POST deletes |
| `/refuel/` | `refuel_create` | Tankování: the refuelling form |
| `/refuels/` | `refuel_dashboard` | Přehled tankování: every refuelling, pending ones highlighted |
| `/refuels/<pk>/` | `refuel_detail` | One refuelling, with review actions |
| `/refuels/<pk>/upravit/` | `refuel_edit` | Correct a refuelling |
| `/refuels/<pk>/schvalit/` | `refuel_approve` | POST only |
| `/refuels/<pk>/smazat/` | `refuel_delete` | GET confirms, POST deletes |
| `/hours/export/` | `time_worked_export` | CSV |
| `/hours/detail/export/` | `time_worked_detail_export` | CSV |
| `/machines/export/` | `machine_dashboard_export` | CSV |
| `/machines/detail/export/` | `machine_usage_detail_export` | CSV |
| `/machines/fuel/export/` | `machine_refuel_export` | CSV |
| `/machines/fuel/detail/export/` | `machine_refuel_detail_export` | CSV |
| `/materials/export/` | `material_dashboard_export` | CSV |
| `/materials/detail/export/` | `material_detail_export` | CSV |
| `/media/<path>` | `protected_media` | Job photos, manager only (and a pending job's author) |
| `/manifest.webmanifest`, `/sw.js`, `/offline/` | `web_manifest`, `service_worker`, `offline` | PWA, public |

`entry.py` holds `EntryPage`, the entry page both forms are built on: the row and sum buttons, the unbound rebuild, the error banner, the page context and writing the rows. `sections.py` holds the sections (`JOB_SECTIONS`, `REFUEL_SECTIONS`), each owning its rows end to end: how they render, how they come off a recorded entry, which retired records they keep pickable, and how they are stored. `kinds.py` holds the entry kinds, `JOB` and `REFUELLING`: what each entry is (model, form, sections, own fields, templates, messages), the hooks where the two differ (author, form kwargs, edit pre-fill, page-level rule, extra rows, extra context), the shared `page` / `is_valid` / `save`, and the review helpers (`_review_on_submit`, `_approve`). `views.py` holds the generic `entry_create`, `entry_edit` and `entry_approve`, which `urls.py` wires to each kind under the URL names in the table above, plus the job's read-only pages. `refuels.py` holds the refuelling's read-only pages. `reports.py` holds the reports, exports and list helpers. `REVIEWER_ROLES` lives in `accounts/decorators.py`, so neither module imports the other for it.

The reports stay a module rather than a separate app: they aggregate only `workorders` models, and a separate app would need shared helpers moved out to avoid a circular import, for no behaviour change.

The bottom nav is hardcoded in `base.html`. Everyone gets Zpracování, Tankování and Souhrn; managers also get Přehled, Stroje and Materiál. `<body class="page-{{ url_name }}">` enables page-scoped CSS, so renaming a URL name drops that page's styles.

### Desktop layout

Phones and desktops get the same HTML. The phone layout is the default; one `@media (min-width: 900px)` block at the end of `app.css` rearranges it for wide screens, so no device is detected and a resized window or rotated tablet just reflows:

- The bottom nav is the same on every width; it was tried as a top bar on desktop and deliberately kept at the bottom.
- `main` widens from 480px to 640px, which is enough for the job form and `job_detail`. A page that holds tables opts into 1200px with `{% block main_class %}wide{% endblock %}`: today Přehled, Přehled tankování, Souhrn, Stroje and Materiál. A class set by the template, rather than `body.page-<url_name>`, so renaming a URL can't drop it.
- The filter card's form (`.filter-form`) lays its fields side by side, with any errorlist on a row of its own.
- `job_detail` and `job_edit` with photos pin the photo panel at the right (see [Photos](#photos)), and `main.with-photo-panel` sits beside it.

Separate desktop templates chosen by user agent were considered and rejected: the user agent is unreliable (iPads report as Macs), and every page and error path would need rendering and testing twice.

## Roles and permissions

| Role | `is_staff` / `is_superuser` | Access |
|---|---|---|
| `WORKER` | no | Zpracování, Tankování and Souhrn; own records only, plus the fleet's machine and fuel totals on Souhrn; submissions await approval |
| `MANAGER` | no | adds Přehled, Stroje, Materiál and everyone's records |
| `ADMIN` | yes / yes | adds the Django admin |

The gates:

- **`role_required(*roles)`** on views. Anonymous users get the login redirect; the wrong role gets a 403. The `/jobs/` pages (except `job_edit` and `job_photo`), Stroje and Materiál all use it. `job_edit`, `job_photo` and `protected_media` are `login_required` and ask `Kind.may_edit`, which also admits a pending job's author. Hiding a nav link is not access control.
- **`User.is_manager_or_admin`** for the nav and query scoping.
- **`AdminSessionRequiredMiddleware`** on `/admin/` (below).

Further rules:

- **Superusers bypass all three**, because `createsuperuser` sets no role.
- **Django permissions are unused.** `auth.Group` is unregistered and the user admin hides groups and permissions. Every admin user is a superuser anyway.
- **`ADMIN` accounts get both `is_staff` and `is_superuser`.** `is_staff` alone shows an empty admin. `seed_data` and `CustomUserAdmin.save_model` derive both flags from `role`.

### The admin is a 404 unless you are already an admin

The server is public, and Django's admin login form would otherwise be a superuser password form at the URL every scanner tries. `accounts/middleware.py::AdminSessionRequiredMiddleware` answers **404** for everything under the admin prefix, `/admin/login/` included, unless `user.has_admin_access`:

```python
self.is_active and self.is_staff and (self.is_superuser or self.role == self.Role.ADMIN)
```

The only login form left is the app's own `/login/`, which axes rate-limits. Admins log in to the app first, then open `/admin/`.

- **404, not a redirect.** A redirect would confirm the admin exists.
- **Middleware order matters.** It sits **above `CommonMiddleware`**, or `APPEND_SLASH` turns `/admin` into a revealing 301. It sits above `CsrfViewMiddleware` too, so an anonymous POST is a 404 rather than a 403. Being above `AuthenticationMiddleware`, it resolves the user itself with `get_user`.
- **The prefix comes from `reverse('admin:index')`**, read lazily, and the user is looked up only for admin paths.
- **The header link uses the same property.**
- **It hides the login form, not the admin's existence.** `/static/admin/` still shows there is one. The `Caddyfile`'s commented IP block or a VPN are optional extra layers.

Tests: `AdminGateTests`, `AdminLinkTests` and the smoke script, which also requests `/admin` without the slash.

## Filter forms

Every filter form subclasses `DateRangeFilterForm`. It holds `date_from`/`date_to`, the „od ≤ do" check, and `filter(queryset)`:

| Request | Result |
|---|---|
| no querystring (`is_bound` false) | everything in scope |
| valid filter | filtered |
| **invalid** filter | **`.none()`**, plus a warning |

Returning everything for a bad filter, under a "filtered results" heading, would look like an answer. A subclass declares `lookups` (field name to ORM lookup, or to a callable returning a `Q`) and `date_lookup` (`performed_on`, or `work_order__performed_on` for row-level pages), plus a `field_order` so the dates render last.

**Worker scoping** is done in the queryset, never by hiding fields. Only `time_worked` needs it, being the only filtered page a worker can open, and only for its labour tables: its machine and fuel tables are shared on purpose (see [Souhrn](#souhrn)). `TimeWorkedFilterForm` deleting its `worker` field for a worker is cosmetic; the queryset filter is what makes `?worker=<someone>` a no-op (`test_worker_cannot_bypass_restriction_via_worker_param`). Don't add scoping to `role_required` views.

**Quick date ranges.** Vše, posledních 7 dní, posledních 30 dní and minulý měsíc come from `DATE_PRESETS` / `_date_preset_links`. They are plain links that set `date_from`/`date_to`, keep the other parameters and drop the tables' „Zobrazit více" counts. The spans include today, and the active one is highlighted.

A new filtered page needs both:

- `**_list_page_context(request, rows)`: `rows`, `querystring` (the filter, for the export links) and `date_presets`.
- The `_filter_card.html` include, and `_shown_count.html` / `_show_more.html` around each table.

## Deliberately absent

- **Stock balances.**
- **A REST API, htmx, widget_tweaks.** All were installed, never used, and removed.
- **A JS framework or CDN scripts.** Three enhancement scripts on the job form, plus `pwa.js`.
- **A CSS framework or per-template CSS.** One `app.css`. Every colour is a custom property declared for light and dark; dark mode follows the OS, with no toggle.
- **Soft deletes.** Catalog entries are retired with `is_active=False` and protected by `PROTECT`.
