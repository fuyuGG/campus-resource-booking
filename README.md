# Campus Reserve

A local campus learning-resource booking application for the WM9QF-15 group project. Students and staff reserve places in dated slots. Administrators publish schedules, allocate teaching, manage bookings and review demand. The interface and documentation are in English. Campus times use Europe/London.

## Update notes · 3 December 2026

- Added a double-click Windows launcher that prepares the virtual environment and opens the app in the default browser.
- Prevented overlapping reservations across resources for the same member, including bookings made on their behalf, moves, restorations and owner corrections. Existing records are preserved.
- Added exact booking-ID search, reason and owner corrections with an audit trail, and time-slot and available-place filters.
- Protected schedule edits from stale forms. Study rooms and labs support up to 200 places, academic support up to 20, and exclusive resources one.
- Counted uncancelled reservations as completed when their slots end, synchronised on authenticated access. Retiring a resource preserves past usage and still requires administrators to resolve unended bookings.
- Made report totals and programme counts use one SQLite snapshot. Daily reports distinguish unreserved open places from unavailable supply. The weekday heatmap highlights the busiest weekday or tied weekdays.

## Run locally

Double-click **Start Campus Reserve.bat** in the project folder. On the first run, install Python 3.13 with the Windows Python launcher (`py`) if needed. The script creates `.venv` when missing, installs the required packages and opens <http://127.0.0.1:5050/> in your default browser. The first installation needs internet access. Keep the server window open while using the app. Press **Ctrl+C** in that window to stop it. Launching again opens the existing local service.

Open the project folder in PyCharm. On the development machine it is at `D:\Project\campus-resource-booking`. Select `.venv\Scripts\python.exe` as the interpreter and run **Campus Booking** or **run.py**. Open <http://127.0.0.1:5050/>. To set up a fresh checkout with Python 3.13 on Windows:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Use `run.py --port 5051` to choose another port. The runtime uses Flask, Jinja, SQLite and tzdata. Charts use a locally bundled copy of Chart.js 4.4.9, with its MIT licence in `booking/static/vendor/`. No frontend build or online chart service is required.

## Using the workspace

Choose **Student**, **Staff** or **Administrator** on the start page. Students and staff share member permissions. Sign out to switch between synthetic profiles. This version uses a local-only demo identity selector. Registration, password-based sign-in and university identity verification remain future work.

- **Find a resource** by name, code, type, department and date. Choose a time, select a reason and confirm. A partly occupied shared slot shows the remaining places. **My bookings** lets members find, move and cancel their own reservations before the slot starts. An unsuccessful move preserves the original place.
- **Refresh** reloads the current list with its filters. Dropdown and date filter changes apply immediately. Search text can be submitted with Enter. The native date picker follows the browser and operating-system locale. All dates are sent to the service as ISO dates. Changes to bookings or schedules require an explicit save.
- **Resources** and **Courses** have an Add button opening a modal and separate editing drawers. Open **Retire** to review a resource. An exact resource and status filter takes an administrator to booked reservations whose slots have not ended, including sessions in progress. An unused resource can be deleted. Retiring a published one preserves its schedule and history.
- Inside the course editor, every teaching allocation is listed. Cancel a future allocation and confirm in its popover to release the slot. Its opening flag and capacity are preserved. Started allocations remain available for historical review.
- In **Schedule**, select one or more resources, dates and time-slot templates. Publishing only fills missing slots. Adjust a published future slot to open or close it, change its capacity, or assign a course. Resolve outstanding reservations before assigning teaching or closing a slot.
- Administrators can book on behalf of a member, filter **All bookings**, confirm completion after a slot ends and remove a mistaken future booking after confirmation. Cancel booking opens a confirmation popover. Confirming releases the place and retains the record as CANCELLED. Administrators can select **Restore booking** on a cancelled future reservation, review the original slot, and choose **Keep cancelled** or **Confirm restoration**. Restoration keeps its ID, owner and original slot, checks eligibility and availability again, and records the action in the audit log. If the slot is full, the bookings page shows a notification and keeps the reservation cancelled. Delete mistaken booking permanently removes an erroneously entered future reservation and retains an audit event. Admin lists paginate booking records in groups of 25.

## Resource and slot model

| Resource type | Default places | One reservation covers |
| --- | ---: | --- |
| Study room | 8 | One desk |
| Computer laboratory | 12 | One workstation |
| Group workspace | 1 | The room, reserved by one representative |
| Specialist equipment | 1 | One individually listed item |
| Academic support | 4 | One place in a group session. Set a dated slot to 1 for individual support. |

Members may hold only one valid reservation across resources at any instant. Adjacent slots can be booked. Administrators check the member's schedule when booking on their behalf, moving, restoring or reassigning a booking. Existing records are retained. Before the start, members can edit the reason and administrators can correct the owner. Changes record the previous and new owner and reason. Enter a booking number with or without # to search by exact ID.

Each booking reserves one place. A person can hold up to three booked or completed places on the same campus date across all resources. Cancellation frees a place in this daily allowance. The limit follows the booking owner when an administrator books, restores, moves or transfers a booking. Existing bookings are retained.

In **All bookings**, administrators can see the booking owner's name, email, campus ID, department and programme. Search accepts names, emails and campus IDs, and the department and programme filters can be combined. Missing demo profiles receive a unique ID in the form u followed by seven digits and an example.invalid email address.

In **Resources**, set **Booking eligibility** to **All** or select one or more departments. A restricted resource is bookable only by students in those departments. Administrators can book on behalf of an eligible student. Existing resources start at All, and changing eligibility preserves existing bookings.

Retirement leaves ended bookings and historical demand intact. Study rooms and labs have a ceiling of 200 places per slot, academic support 20, and exclusive resources one. A schedule form checks its version before saving. The directory supports date, time and available-place filters. Daily reports distinguish open unreserved places from unavailable published capacity and mark days without opening. The weekday/time-slot matrix shows reserved and open places on one reporting snapshot.

Each resource has a unique code. Daily slots are S1 09:00–11:00, S2 11:00–13:00, S3 14:00–16:00, S4 16:00–18:00, S5 18:00–20:00 and S6 20:00–22:00. The lunch interval has no template. Publication copies the resource's current capacity to the dated slot. An unpublished slot is closed.

The synthetic catalogue uses Warwick campus names. Source references for the Library, its study spaces, computing labs R0.39 and R0.41, The Oculus and Zeeman Building rooms are [Warwick study spaces](https://warwick.ac.uk/students/academic-essentials/lectures-to-labs/study-spaces/), [lecture theatre locations](https://warwick.ac.uk/fac/sci/maths/currentstudents/ughandbook/locations/) and [The Oculus room directory](https://warwick.ac.uk/services/idg/services-support/av/theoculus/). Resource codes, booking arrangements, equipment loans, support sessions, capacities, schedules and demand are simulated for this prototype.

## Reading the reports

The **Historical usage** date range covers slots that have ended. Resource demand is a horizontal bar chart. Demand by daily slot, demand by date and cancellations by scheduled date are line charts. Utilisation, cancellations, published slot states and booking pressure are shown as doughnuts. Capacity flags can be compared by resource. Each chart includes its underlying values in **View data**.

Utilisation divides valid bookings by places in open slots without a teaching allocation. The cancellation rate divides cancellations by all retained booking records. BOOKED and COMPLETED count as valid historical reservations. Underuse means less than 25% of capacity. The student programme pie shows shares of valid student bookings. If any represented programme has fewer than five distinct students, its entire breakdown is withheld.

**Upcoming** is a separate report tab. Both tabs can be filtered by dates, type, department and a single resource/location. Each tab remembers its own filters in the signed-in session. Navigation lists also restore their last applied filters. Signing out clears that session. The upcoming dashboard measures current booked places, cancellations, published slots, pressure, demand and programme usage for slots that have yet to start. A resource ranking is inapplicable when only one resource is selected. **Weekly trend** appears on the upcoming tab. Two lines count currently BOOKED and already CANCELLED records for slots whose start is still ahead. Both are grouped by the Monday of the scheduled week. The chart includes zero weeks within the future window and excludes completed and already-started slots.

## Data and testing

On first launch the app creates `instance/campus.sqlite3` and a random local session key. Existing installations receive the versioned fixture update once, in a transaction. It preserves existing bookings, schedule links and edited catalogue entries. The extended fixtures add up to four weeks of history and six weeks of upcoming slots relative to installation. They include three student programmes, both quiet and busy slots, teaching, and cancellations. The original hand-worked lab example covers 24 open places, 15 valid bookings and one cancellation on the day before first initialisation.

Relaunching the application keeps edits. To generate a fresh synthetic database manually, stop the application, move the SQLite file to a backup location and start the app again. Local databases, logs, keys and virtual environments are excluded from Git.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

The automated suite uses temporary databases and a fixed clock. Core coverage includes booking concurrency, ownership, CSRF, rescheduling rollback, stale versions, capacity limits and report denominators.

| Path | Responsibility |
| --- | --- |
| `run.py`, `booking/__init__.py` | Server, session, bootstrapping and request checks |
| `booking/web.py`, `booking/templates/`, `booking/static/` | Routing, forms, drawers, filters and charts |
| `booking/operations.py`, `booking/rules.py` | Permissions and booking, resource and scheduling rules |
| `booking/db.py`, `booking/schema.sql` | Connections, transactions, schema, indexes and audit events |
| `booking/seed.py`, `booking/warwick_demo.py` | Base fixtures and versioned synthetic data |
| `booking/reports.py`, `booking/charts.py`, `tests/` | Reporting calculations, chart datasets and regression tests |

Writes use parameterised SQL and SQLite `BEGIN IMMEDIATE` transactions with foreign-key enforcement. A partial unique index prevents duplicate active reservations. Booking and audit writes commit together. A booking stores its owner, creator, UTC timestamps and programme snapshot. Teaching courses and student degree programmes are separate entities.

An uncancelled reservation counts as delivered when its slot ends, regardless of attendance. On the next authenticated request, ended BOOKED records become COMPLETED, including reservations for retired resources. Historical usage includes both states. The weekday heatmap ranks days by total reservations during the filtered period, shows ties, and colours time slots by reservation volume.
