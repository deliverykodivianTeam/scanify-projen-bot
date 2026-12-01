# Developer Handoff — Kodivian Progen Desktop Bot & Scanify Integration

This document summarizes what has been built so far, key technical findings from inspecting **Progen ERP**, and the exact next steps to continue development.

---

## 1. Current Project Status

| Sprint | Scope | Status |
| :--- | :--- | :--- |
| **Sprint 0** | Progen UI discovery, `kodivian-progen-bot/` scaffold, models, providers, `DryRunUiBackend` (`10/10` tests) | **Completed** |
| **Sprint 1** | Medopharm FoxPro `Purchase/Expense Voucher (Direct)` engine (`Purchase Details` subform, `DD/MM/YYYY` formatting, tax splitting, popup watcher, `14/14` dry-run tests) | **Code & Tests Done; Live UAT Pending** |
| **Sprint 2** | `Find` duplicate guard mapping, popup/retry hardening | **Not Started** |
| **Sprint 3** | `scanify-core` `ProgenErpAdapter`, Scenario 2 backend validator, `/progen/bot/*` endpoints | **Not Started** |
| **Sprint 4** | End-to-end Scenario 2 routing + Scanify UI integration | **Not Started** |
| **Sprint 5** | PyInstaller `.exe` packaging & unlocked Windows runner setup | **Not Started** |
| **Sprint 6** | Scenario 1 daily PO & GRN automated email ingestion into PostgreSQL | **Not Started** |
| **Sprint 7** | Scenario 1 3-way matching engine & ERP posting go-live | **Not Started** |

---

## 2. Key Technical Findings About Progen ERP

1. **Application Stack:** Progen (`Inventory Module (Medopharm)`) is a **32-bit Visual FoxPro desktop app** (`class_name: inv2017x9c000000`), not a browser web app, so Playwright cannot automate it—Windows UI Automation (`pywinauto` with `backend="uia"`) is used instead.
2. **Window Title:** Use `--title "Medopharm"` (exact title: `Inventory Module (Medopharm)`). `backend="uia"` exposes all buttons, edits, combos, radio buttons, and grids cleanly, whereas `win32` only sees empty wrapper HWNDs.
3. **Why Coordinate-Region Matching Is Required:** Visual FoxPro dynamically reorders child `Window[i]` z-order indices and reuses generic names (`Text1`, `Text2`, ..., `Text43`) across panels. `ControlSelector` (`src/progen/selectors.py`) and `PywinautoBackend` (`src/progen/ui_backend.py`) solve this via `top_min` / `top_max` / `left_min` / `left_max` bounding-box matching.
4. **Screen & Permission Rules Observed on `Purchase/Expense Voucher (Direct)`:**
   * Must select an active Financial Year (e.g., `Year: 2627`, `Series: EXP`) and log in as a user with Create/Save/Attachments rights (otherwise Progen raises `Application Message: You do not have the rights for this action !`).
   * `Party Name` (`Text6`) / `Party A/c` (`Text10`) must be filled before clicking `Attachments` (otherwise Progen raises `Validation Message: Party's Sub-Ledger Code must be specified.`).
   * `Bill/Taxable Value`, `Tax`, and `Tax Invoice Value` on the main screen are calculated from the **`Purchase Details`** subform (`Purchase Details` → `GS Ind.`, `HSN/SAC`, `Item Description`, `Qty.`, `UOM`, `Rate`, `IGST`/`CGST`/`SGST` %, `ITC Eligibility` → `Add` → `Back`).
   * Dates use `DD/MM/YYYY` format (handled by `format_progen_date()` in `src/models.py`).
   * Bottom buttons (`Extra Info.`, `Notes`, `Attachments`) sit at `top=986..1031` and may be partially covered by the Windows 11 taskbar during manual inspection (UIA can still click them, or enable auto-hide taskbar when inspecting manually).

---

## 3. Repository Map (`kodivian-progen-bot/`)

* `tools/inspect_progen.py` — UIA tree dumper, visible-control summary generator, and window screenshot tool.
* `tools/encrypt_credentials.py` — Fernet encryption helper for `.env` secrets.
* `config/progen_medopharm_draft.json` — Pre-mapped Medopharm selectors from captures `093237` (`New Mode`) and `094259` (`Purchase Details`). Keeps `"configured": false` until live mapping is finished.
* `src/models.py` — `InvoicePayload`, `LineItem`, `VendorInfo`, `PostingResult`, `format_progen_date()`, and `InvoicePayload.from_scanify_extraction()`.
* `src/progen/selectors.py` — Pydantic selector schemas including `PurchaseDetailsSelectors` and `ControlSelector` region filters.
* `src/progen/ui_backend.py` — `PywinautoBackend` (live Windows UIA) and `DryRunUiBackend` (test simulator).
* `src/progen/session.py` — Launch/attach, username/password login, and ` Clear` / `ESC` reset.
* `src/progen/duplicate_guard.py` — Pre-post duplicate check (currently toggleable via `duplicate_search.enabled`).
* `src/progen/invoice_poster.py` — Step-by-step state machine for Scenario 2 posting and failure screenshot capture.
* `src/providers/local_file.py` & `src/providers/scanify_api.py` — Local inbox queue (Phase 1) and Scanify Core API client (Phase 3).
* `tests/` — Unit and dry-run tests (`14/14` passing).

---

## 4. Exact Next Steps to Continue

### Step A — Verify Local Setup & Tests
```powershell
cd kodivian-progen-bot
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

### Step B — Complete Sprint 1 Live UAT Posting
1. Open **Inventory Module (Medopharm)** → **Purchase/Expense Voucher (Direct)** → click **`New`** → fill a test **`Party Name`** (e.g., `1MG TECHNOLOGIES PVT LTD`).
2. Click **`Attachments`** (bottom-left) so the attachment window opens, then run:
   ```powershell
   python tools/inspect_progen.py --title "Medopharm"
   ```
   *(Also run once on the Progen Login screen if login is a separate window.)*
3. Check two manual behaviors on a test entry in Progen UAT:
   * Whether **`Gen. Entries`** must be clicked before **`Save`**.
   * Whether **`Voucher No.`** populates into the top-right `Text5` box or a confirmation popup after clicking **`Save`**.
4. Copy `config/progen_medopharm_draft.json` → `config/progen_selectors.json`, update `attachment` (`add_file_button`, `save_close_button`), `login_window`, and `confirmation` if needed, and set `"configured": true`.
5. Copy `.env.example` → `.env`, configure `PROGEN_USERNAME` / `PROGEN_PASSWORD` (or encrypted via `tools/encrypt_credentials.py`), copy `samples/sample_invoice.json` into `samples/inbox/`, and test 1 live UAT voucher:
   ```powershell
   python -m src.runner --provider local --mode live --once
   ```

### Step C — Move to Sprint 2 & Sprint 3
1. **Sprint 2:** Inspect the **`Find`** dialog, map `duplicate_search` selectors, and enable `"enabled": true` in `config/progen_selectors.json`.
2. **Sprint 3 (`scanify-core/kodivian_scanify`):**
   * Register `'PROGEN'` in `src/integrations/erp-adapter.interface.ts` and `src/integrations/erp-integration.service.ts`.
   * Implement `DirectPostingValidationService` (porting math/GST checks from `scanify-client-kodivianscanify/src/services/invoiceValidationEngine.js` + `DuplicateDetectorService`).
   * Create `progen_posting_jobs` + `progen_vendors` PostgreSQL tables and implement `/progen/bot/claim-next`, `/progen/bot/jobs/:id/pdf`, `/progen/bot/jobs/:id/heartbeat`, and `/progen/bot/jobs/:id/complete` matching `src/providers/scanify_api.py`.
   * Switch `.env` to `BOT_PROVIDER=scanify` and `BOT_MODE=live`.
