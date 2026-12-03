"""An idempotent, additive upgrade of the project's synthetic campus scenario."""
from datetime import datetime, time, timedelta, timezone
from random import Random

from .db import LONDON, now, stamp
from .rules import DAILY_PLACE_LIMIT

# Keep the original record IDs so existing schedules and bookings retain their links.
REPLACEMENTS = [
    ("LIB-204", "Quiet Reading Room", "LIB-SIL", "Silent Study Room", "Library · Floor 2 Extension",
     "Individual places for silent reading in the Library."),
    ("CSC-112", "North Computing Lab", "LIB-R039", "R0.39 Computing Lab", "Library · R0.39",
     "A workstation for programming, coursework or data analysis."),
    ("WMG-G03", "Collaboration Studio", "OC-104", "Oculus Project Room", "The Oculus · OC1.04",
     "One group representative reserves this project space."),
    ("WMG-E07", "Portable Data Logger", "OC-CAM01", "Document Camera 01", "The Oculus · OC0.03",
     "An individually tracked document camera for a practical session."),
    ("WMG-H01", "Python Study Clinic", "MS-A101", "Python Support Seminar", "Zeeman Building · A1.01",
     "One seat in a small-group programming clinic."),
]

EXTRA = [
    ("LIB-LOUNGE", "Library Study Lounge", 1, 2, "Library · Floor 1", "Individual desks near the Library bridge.", 8),
    ("LIB-R041", "R0.41 Computing Lab", 2, 3, "Library · R0.41", "Workstations for independent lab practice.", 12),
    ("OC-105", "Oculus Group Workshop", 3, 1, "The Oculus · OC1.05", "A shared room reserved by one group representative.", 1),
    ("OC-AV02", "Presentation Kit 02", 4, 1, "The Oculus · OC1.07", "One portable kit for a practice presentation.", 1),
    ("MS-B101", "Quantitative Methods Clinic", 5, 1, "Zeeman Building · B1.01", "Four places in a tutor-led problem-solving session.", 4),
    ("LIB-TRAIN", "Library Training Room", 5, 2, "Library · Floor 2", "A small-group research skills workshop.", 4),
]


def expand_demo(conn):
    release = "warwick-catalogue-and-demand-v2"
    if conn.execute("SELECT 1 FROM demo_releases WHERE name=?", (release,)).fetchone():
        return
    for old_code, old_name, code, name, location, description in REPLACEMENTS:
        conn.execute("""UPDATE resources SET resource_code=?,name=?,location=?,description=?
            WHERE resource_code=? AND name=? AND NOT EXISTS(SELECT 1 FROM resources WHERE resource_code=?)
            AND NOT EXISTS(SELECT 1 FROM audit_events WHERE target_type='resource' AND target_id=resources.id)""",
            (code, name, location, description, old_code, old_name, code))

    conn.execute("INSERT INTO programmes(code,name) VALUES('ENG','Engineering') ON CONFLICT(code) DO NOTHING")
    programmes = [row[0] for row in conn.execute("SELECT id FROM programmes WHERE code IN ('AI','DS','ENG') ORDER BY code")]
    people = []
    for i in range(24):
        programme = programmes[i % len(programmes)]
        cur = conn.execute("""INSERT INTO users(user_code,display_name,person_type,role,department_id,programme_id)
            VALUES(?,?,'STUDENT','MEMBER',1,?) ON CONFLICT(user_code) DO NOTHING""",
            (f"FIXTURE-S{i+1:02}", f"Sample student {i+1:02}", programme))
        if cur.rowcount:
            people.append((cur.lastrowid, programme))
    course = conn.execute("""INSERT INTO courses(course_code,name,department_id)
                           VALUES('DEMO-RM','Research Methods Workshop',1) ON CONFLICT(course_code) DO NOTHING""")
    course_id = course.lastrowid if course.rowcount else None
    rng = Random(94415)
    moment = now()
    occupied = {}
    daily_places = {}
    for code, name, kind, department, location, description, capacity in EXTRA:
        cur = conn.execute("""INSERT INTO resources(resource_code,name,type_id,department_id,location,description,booking_capacity)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(resource_code) DO NOTHING""",
            (code, name, kind, department, location, description, capacity))
        if not cur.rowcount:
            continue
        resource = cur.lastrowid
        for offset in range(-28, 43):
            if offset == -1:  # Leave the original one-day hand-worked example intact.
                continue
            date = moment.date() + timedelta(days=offset)
            if date.weekday() == 6 and kind in (4, 5):
                continue
            for template in rng.sample(range(1, 7), 2):
                course_key = course_id if rng.random() < 0.09 else None
                opened = rng.random() > 0.08
                slot_id = conn.execute("""INSERT INTO resource_slots(resource_id,slot_date,time_slot_id,is_open,
                    capacity,course_id) VALUES(?,?,?,?,?,?)""",
                    (resource, date.isoformat(), template, int(opened), capacity, course_key)).lastrowid
                if course_key or not opened or not people:
                    continue
                start = datetime.combine(date, time((9,11,14,16,18,20)[template-1]), LONDON)
                if start <= moment < start + timedelta(hours=2):
                    continue
                active = "COMPLETED" if start + timedelta(hours=2) <= moment else "BOOKED"
                busy = occupied.setdefault((date,template),set())
                available = [person for person in people if person[0] not in busy
                             and (active != "BOOKED" or daily_places.get((date, person[0]), 0) < DAILY_PLACE_LIMIT)]
                count = rng.randint(0, min(len(available), capacity))
                cancelled = int(rng.random() < 0.32 and count < len(available))
                selected = rng.sample(available, count + cancelled)
                busy.update(uid for uid, _ in selected[:count])
                for index, (uid, programme) in enumerate(selected):
                    status = "CANCELLED" if index >= count else active
                    if status == "BOOKED":
                        daily_key = (date, uid)
                        daily_places[daily_key] = daily_places.get(daily_key, 0) + 1
                    created = min(start - timedelta(days=rng.randint(1, 7)), moment - timedelta(days=1))
                    updated = start + timedelta(hours=2) if status == "COMPLETED" else created
                    if status == "CANCELLED":
                        updated = min(created + timedelta(hours=2), moment)
                    utc = updated.astimezone(timezone.utc).isoformat(timespec="seconds")
                    conn.execute("""INSERT INTO bookings(resource_slot_id,user_id,created_by_user_id,programme_id_at_booking,
                        status_code,reason_code,created_at_utc,updated_at_utc,cancelled_at_utc)
                        VALUES(?,?,?,?,?,'Coursework',?,?,?)""",
                        (slot_id,uid,uid,programme,status,created.astimezone(timezone.utc).isoformat(timespec="seconds"),
                         utc,utc if status=="CANCELLED" else None))
    conn.execute("INSERT INTO demo_releases VALUES(?,?)", (release,stamp()))
