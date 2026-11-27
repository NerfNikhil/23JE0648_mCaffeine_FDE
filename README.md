# NIKHIL KUMAR · 23JE0648
## PEP Brands | Purchase Order Desk

An Operations Executive uploads a purchase order, corrects extracted data and sends it to Finance. Finance approves or rejects with a reason. A rejected PO returns to its creator for correction. Every decision records the actor and server time.

**Repository name** `23JE0648_mCaffeine_FDE`  
**Live URL** https://pep-order-desk.onrender.com

| Reviewer username | Role | Demo password |
|---|---|---|
| creator1 | Creator | iBUBx4Urdfilk7Bv |
| creator2 | Creator | YrWxO_UR5ojLqN_7 |
| approver1 | Approver | LINUWqyNBNA--wB4 |
| lead1 | Creator and Approver | rbEQAbWngXWNip37 |

Replace these four password cells with the reviewer-only test logins after deployment. Use synthetic documents in the public demo. Infrastructure credentials belong only in the host environment.

### Run locally

With Docker Desktop running, open a terminal in the directory containing this README.

```sh
docker compose up --build -d
docker compose exec desk cat /home/desk/data/test-logins.txt
```

Open http://localhost:8000 and sign in as creator1. The second command prints the four local demo passwords generated on first startup. A named volume persists local data. To stop, run `docker compose down`.

Alternatively, install Python 3.12+ and Poppler (the command `pdftotext -v` must work), then run `python -m pip install -r requirements.txt` followed by `python app.py`. In this mode the generated local passwords are in `.local/test-logins.txt`. Run `python -m unittest -v` for the workflow tests.

### Deploy

1. Create the public repository named above. Push the supplied commit history. The outer delivery ZIP includes a Git bundle and restore instructions.
2. Create a free Supabase project. Create a **private** storage bucket (e.g. `purchase-orders`). Copy its project URL, server-side service-role key, and PostgreSQL session-pooler connection URI with its database password and TLS enabled. Keep the private `order_desk` schema outside the schemas exposed by the Supabase Data API.
3. Connect the repository to a free Render web service using the included Dockerfile and Blueprint (`render.yaml`). Enter the values named in `.env.example` in the host environment. `STORAGE_URL` is the base Supabase project URL, `STORAGE_KEY` the server-side key, `STORAGE_BUCKET` the private bucket name, and `DATABASE_URL` the PostgreSQL URI. Set four different reviewer-only passwords before first boot. They initialize accounts once. Use `APP_MODE=production`.
4. Visit `/health` and confirm HTTP 200. Test all four logins, submit and approve a sample, restart the service and confirm the creator can still open the original PDF. Fill in the live URL and reviewer credentials above. Complete the transcript instructions in `ai-session/`.

### PDF reading and checks

L1 extracts header fields and total. L2 extracts SKU, description, quantity, price and amount. Poppler preserves columns, regular expressions identify labels, and indented continuation text extends descriptions. Recognizable header labels distinguish usable text from garbage. Users can edit every extracted value. Valid currency is stored in integer paise and checked with decimal arithmetic. Dates are stored in ISO format and shown day first.

| Sample | Expected result |
|---|---|
| 1 · Digital | Five lines, including the wrapped body scrub description. Total ₹2,54,200. |
| 2 · Mismatch | Three lines total ₹1,24,500. Printed ₹1,42,500 blocks submission until corrected. |
| 3 · Resent | Upload after sample 1. The database rejects the repeated PO number without revealing ownership. |
| 4 · Garbled | A blank manual-entry draft links to the original. Enter the details by hand. |

The server rechecks required fields, positive values, each line calculation and the aggregate total at submit. A difference above ₹1 blocks submission. A PO with zero line items explicitly shows “Line items not checked”. Ambiguous table rows require manual review. OCR is optional and unimplemented. A future OCR path could render unreadable pages, deskew them, recognize text and route uncertain fields to the same review form. Additional templates, pagination beyond 100 pages and tax breakdowns need further work.

### Request journey and authorization

```mermaid
flowchart TD
    Browser[Signed-in browser] --> App[Python WSGI service]
    App --> Parser[Poppler and PO parser]
    Parser --> App
    App --> DB[(PostgreSQL)]
    App --> Storage[Private object storage]
    App --> Review[Editable draft]
```

The browser sends the PDF plus a CSRF token. The backend verifies the session, Creator role and 5 MB limit, parses the text, reserves the normalized PO number, records the draft and creation event, uploads the original, and commits before redirecting to review. A failed upload rolls back the draft. Original-file requests repeat the ownership/role check before streaming the private object. Local mode uses SQLite and local files. Hosted mode requires PostgreSQL and object storage.

`app.py` enforces authentication, ownership, allowed transitions and CSRF on the server. Missing sessions get 401. A forbidden role or self-decision gets 403. Viewing another creator’s private PO gets 404 to conceal its existence. Approvers see the submitted queue. Only owners can edit drafts and rejections. Decisions use a conditional update on status and version. Concurrent or stale decisions get 409. That update and the append-only history entry share one transaction. An approved PO is final.

`backend.py` implements bcrypt, hashed opaque sessions, database transactions and file storage. `purchase.py` isolates extraction and validation. Jinja renders HTML, and plain JavaScript handles uploads and field feedback. No starter template. If approvals fail, check database readiness via `/health`, then the status code and timestamped server logs. A 403 points to account role or ownership, 409 to a changed order, and a 500/503 requires checking database access or service configuration before retrying. Confirm history before repeating a decision. A process crash between storage upload and DB commit can leave an orphaned object. A production follow-up would reconcile orphans and add login rate limiting.

### Live deployment and testing

The application is deployed on Render using Supabase PostgreSQL and private object storage.

The following functionality has been manually tested on the live application:

- User authentication and role-based dashboard visibility.
- Digital PDF extraction and editable purchase order details.
- Detection of the ₹18,000 total mismatch.
- Correction, submission and approval of purchase orders.
- Duplicate purchase order prevention across users.
- Manual entry fallback for unreadable PDFs.
- Rejection, correction, resubmission and approval.
- Self-approval controls for users with both roles in the UI.

The application uses Render's free instance, so the initial request after inactivity may take 50 seconds or more.