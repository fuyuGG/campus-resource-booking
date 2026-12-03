from datetime import timedelta

from .db import audit, db, now, one, rows, stamp, write
from .rules import (
    DAILY_PLACE_LIMIT, REASONS, RuleError, at, availability, can_book_resource,
    capacity_limit, dates, hours, identity, lookup, number, required,
)


def save_resource(actor_id, data, key=None, *, allowed_departments=None):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        old = lookup("resources", key) if key else None
        kind = lookup("resource_types", data.get("type_id"))
        dept = lookup("departments", data.get("department_id"))
        cap = number(data.get("booking_capacity") or kind["default_capacity"], "capacity")
        if cap > capacity_limit(kind["code"]):
            raise RuleError(f"{kind['name']} capacity cannot exceed {capacity_limit(kind['code'])}.", 400)
        if kind["exclusive"] and cap != 1:
            raise RuleError("An exclusive resource has exactly one reservable place.")
        if old and old["type_id"] != kind["id"] and one("SELECT 1 FROM resource_slots WHERE resource_id=?", (key,)):
            raise RuleError("A published resource must keep its type. Create a new listing for a different type.")
        values = (required(data.get("resource_code"), "resource code", 40), required(data.get("name"), "name"),
                  kind["id"], dept["id"], required(data.get("location"), "location"),
                  (data.get("description") or "").strip()[:1000], cap)
        if key:
            conn.execute("""UPDATE resources SET resource_code=?,name=?,type_id=?,department_id=?,location=?,
                         description=?,booking_capacity=? WHERE id=?""", (*values, key))
        else:
            key = conn.execute("""INSERT INTO resources(resource_code,name,type_id,department_id,location,description,
                               booking_capacity) VALUES(?,?,?,?,?,?,?)""", values).lastrowid
        if allowed_departments is not None:
            selections = set(allowed_departments)
            if not selections or ("ALL" in selections and selections != {"ALL"}):
                raise RuleError("Select All or one or more eligible departments.", 400)
            department_ids = set() if selections == {"ALL"} else {
                lookup("departments", number(selection, "department"))["id"] for selection in selections
            }
            conn.execute("DELETE FROM resource_booking_departments WHERE resource_id=?", (key,))
            conn.executemany("""INSERT INTO resource_booking_departments(resource_id,department_id)
                             VALUES(?,?)""", [(key, department_id) for department_id in sorted(department_ids)])
        audit(actor, "SAVE", "resource", key)
        return key


class StaleSchedule(RuleError):
    pass


def complete_ended_bookings():
    """Materialise ended reservations on access without a background scheduler."""
    moment = now()
    args = (moment.date().isoformat(), moment.date().isoformat(), moment.hour*60+moment.minute)
    due = """status_code='BOOKED' AND resource_slot_id IN (
        SELECT s.id FROM resource_slots s JOIN time_slots t ON t.id=s.time_slot_id
        WHERE s.slot_date<? OR (s.slot_date=? AND t.end_min<=?))"""
    if one("SELECT 1 FROM bookings WHERE " + due + " LIMIT 1", args):
        with write() as conn:
            conn.execute("UPDATE bookings SET status_code='COMPLETED',version=version+1,updated_at_utc=? WHERE "
                         + due, (stamp(), *args))


class OutstandingBookings(RuleError):
    pass


def unfinished_count(key):
    moment = now()
    return one("""SELECT count(*) FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id
               WHERE s.resource_id=? AND b.status_code='BOOKED' AND
               (s.slot_date>? OR (s.slot_date=? AND s.end_min>?))""",
               (key,moment.date().isoformat(),moment.date().isoformat(),moment.hour*60+moment.minute))[0]


def remove_allocation(actor_id, course_id, slot_id):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        slot = lookup("slot_details", slot_id)
        if slot["course_id"] != course_id:
            raise RuleError("The teaching allocation has changed. Refresh the course to see its current timetable.")
        if at(slot, "start_min") <= now():
            raise RuleError("A teaching allocation cannot be removed after its slot has started.")
        conn.execute("UPDATE resource_slots SET course_id=NULL,version=version+1 WHERE id=? AND course_id=?", (slot_id, course_id))
        audit(actor, "REMOVE_TEACHING", "slot", slot_id)


def retire_resource(actor_id, key, restore=False):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        lookup("resources", key)
        if restore:
            conn.execute("UPDATE resources SET is_active=1 WHERE id=?", (key,))
            action = "RESTORE"
        elif one("SELECT 1 FROM resource_slots WHERE resource_id=?", (key,)):
            if unfinished_count(key):
                raise OutstandingBookings("Resolve unfinished bookings before retiring this resource.")
            conn.execute("UPDATE resources SET is_active=0 WHERE id=?", (key,))
            action = "DISABLE"
        else:
            conn.execute("DELETE FROM resources WHERE id=?", (key,))
            action = "DELETE"
        audit(actor, action, "resource", key)
        return action


def save_course(actor_id, data, key=None):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        dept = lookup("departments", data.get("department_id"))
        args = (required(data.get("course_code"), "course code", 40), required(data.get("name"), "name"), dept["id"])
        if key:
            lookup("courses", key)
            conn.execute("UPDATE courses SET course_code=?,name=?,department_id=? WHERE id=?", (*args, key))
        else:
            key = conn.execute("INSERT INTO courses(course_code,name,department_id) VALUES(?,?,?)", args).lastrowid
        audit(actor, "SAVE", "course", key)


def toggle_course(actor_id, key):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        course = lookup("courses", key)
        conn.execute("UPDATE courses SET is_active=? WHERE id=?", (1-course["is_active"], key))
        audit(actor, "TOGGLE", "course", key)


def publish(actor_id, resource_ids, start, end, template_ids):
    first, last = dates(start, end)
    if not resource_ids or not template_ids:
        raise RuleError("Select at least one resource and one time slot.", 400)
    with write() as conn:
        actor = identity(actor_id, admin=True)
        resources = [lookup("resources", k) for k in set(resource_ids)]
        templates = [lookup("time_slots", k) for k in set(template_ids)]
        moment = now()
        for resource in resources:
            kind = lookup("resource_types",resource["type_id"])
            if resource["booking_capacity"] > capacity_limit(kind["code"]):
                raise RuleError(f"Correct the capacity of {resource['resource_code']} before publishing.")
        if first < moment.date() or any(not r["is_active"] for r in resources):
            raise RuleError("Choose active resources and current or future dates.")
        created = 0
        for r in resources:
            for offset in range((last-first).days+1):
                d = (first+timedelta(days=offset)).isoformat()
                for t in templates:
                    if at({"slot_date": d, "start_min": t["start_min"]}, "start_min") <= moment:
                        continue
                    cur = conn.execute("""INSERT INTO resource_slots(resource_id,slot_date,time_slot_id,is_open,capacity)
                        VALUES(?,?,?,1,?) ON CONFLICT(resource_id,slot_date,time_slot_id) DO NOTHING""",
                        (r["id"], d, t["id"], r["booking_capacity"]))
                    created += cur.rowcount
                    if cur.rowcount:
                        audit(actor, "PUBLISH", "slot", cur.lastrowid)
        return created


def edit_slot(actor_id, key, capacity, is_open, course_id, version=None):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        s = lookup("slot_details", key)
        if version is not None and number(version, "schedule version") != s["version"]:
            raise StaleSchedule("Schedule updated. Review the refreshed settings before retrying: "
                            f"{'Open' if s['is_open'] else 'Closed'}, capacity {s['capacity']}, "
                            f"course {s['course_id'] or 'none'}.")
        if at(s, "start_min") <= now() or not s["is_active"]:
            raise RuleError("Only future slots of active resources can be changed.")
        cap = number(capacity, "capacity")
        kind = lookup("resource_types", s["type_id"])
        if cap > capacity_limit(kind["code"]):
            raise RuleError(f"{kind['name']} capacity cannot exceed {capacity_limit(kind['code'])}.", 400)
        if kind["exclusive"] and cap != 1:
            raise RuleError("An exclusive resource has exactly one reservable place.")
        if cap < s["used"]:
            raise RuleError("Capacity cannot be lower than the number of reservations.")
        if is_open not in (0, 1):
            raise RuleError("Choose open or closed.", 400)
        course = lookup("courses", course_id) if course_id else None
        if course and not course["is_active"] and course["id"] != s["course_id"]:
            raise RuleError("Choose an active course.")
        if s["used"] and (course or not is_open):
            raise RuleError("Resolve existing reservations before closing or assigning teaching.")
        conn.execute("UPDATE resource_slots SET capacity=?,is_open=?,course_id=?,version=version+1 WHERE id=?",
                     (cap, is_open, course["id"] if course else None, key))
        audit(actor, "EDIT", "slot", key)


class SlotFull(RuleError):
    pass


def check_overlap(s, uid, exclude=0):
    conflict = one("""SELECT d.*, b.id AS booking_id FROM bookings b
        JOIN slot_details d ON d.id=b.resource_slot_id WHERE b.user_id=? AND b.id<>?
        AND b.status_code IN ('BOOKED','COMPLETED') AND d.slot_date=?
        AND d.start_min<? AND d.end_min>? ORDER BY d.start_min,b.id LIMIT 1""",
        (uid,exclude,s["slot_date"],s["end_min"],s["start_min"]))
    if conflict:
        raise RuleError(f"This member already has booking #{conflict['booking_id']} for "
                        f"{conflict['resource_name']} ({conflict['resource_code']}), {conflict['slot_date']} "
                        f"{hours(conflict['start_min'])}–{hours(conflict['end_min'])}.")


def daily_places_used(user_id, date, exclude=0):
    return one("""SELECT count(*) FROM bookings b JOIN resource_slots s ON s.id=b.resource_slot_id
        WHERE b.user_id=? AND b.id<>? AND s.slot_date=? AND b.status_code IN ('BOOKED','COMPLETED')""",
        (user_id, exclude, date))[0]


def check_owner_rules(slot, owner, exclude=0):
    departments = {row[0] for row in rows(
        "SELECT department_id FROM resource_booking_departments WHERE resource_id=?", (slot["resource_id"],))}
    if not can_book_resource(owner, departments):
        raise RuleError(f"{slot['resource_name']} is restricted to students from its eligible departments.")
    check_overlap(slot, owner["id"], exclude)
    if daily_places_used(owner["id"], slot["slot_date"], exclude) >= DAILY_PLACE_LIMIT:
        raise RuleError(f"This member can reserve at most {DAILY_PLACE_LIMIT} places per day "
                        f"across all resources ({slot['slot_date']}).")


def check_place(slot_id, owner, exclude=0):
    s = lookup("slot_details", slot_id)
    check_owner_rules(s, owner, exclude)
    state = availability(s)
    if state == "Full":
        raise SlotFull("That slot cannot be booked (Full).")
    if state not in ("Available", "Places available"):
        raise RuleError(f"That slot cannot be booked ({state}).")


def book(actor_id, slot_id, reason, owner_id=None):
    with write() as conn:
        actor = identity(actor_id)
        owner = identity(owner_id if owner_id is not None else actor_id)
        if actor["role"] != "ADMIN" and owner["id"] != actor["id"]:
            raise RuleError("Members can only book for themselves.", 403)
        if reason not in REASONS:
            raise RuleError("Choose a booking reason.", 400)
        check_place(slot_id, owner)
        ts = stamp()
        key = conn.execute("""INSERT INTO bookings(resource_slot_id,user_id,created_by_user_id,programme_id_at_booking,
            status_code,reason_code,created_at_utc,updated_at_utc) VALUES(?,?,?,?,'BOOKED',?,?,?)""",
            (slot_id, owner["id"], actor["id"], owner["programme_id"], reason, ts, ts)).lastrowid
        audit(actor, "BOOK", "booking", key)
        return key


def change(actor_id, key, version, action, target=None, *, reason=None, owner_id=None):
    with write() as conn:
        actor = identity(actor_id, admin=action in ("complete","delete","restore"))
        b = lookup("bookings", key)
        if actor["role"] != "ADMIN" and actor["id"] != b["user_id"]:
            raise RuleError("You can only change your own bookings.", 403)
        if number(version, "version") != b["version"]:
            raise RuleError("This booking has changed. Refresh it before trying again.")
        if action == "restore":
            if b["status_code"] != "CANCELLED":
                raise RuleError("Only a cancelled booking can be restored.")
            check_place(b["resource_slot_id"], identity(b["user_id"]), key)
            conn.execute("""UPDATE bookings SET status_code='BOOKED', cancelled_at_utc=NULL,
                         updated_at_utc=?, version=version+1 WHERE id=?""", (stamp(), key))
            audit(actor, "RESTORE", "booking", key)
            return
        if b["status_code"] != "BOOKED":
            raise RuleError("Only a booked reservation can be changed.")
        s = lookup("slot_details", b["resource_slot_id"])
        ts = stamp()
        if action == "complete":
            if at(s, "end_min") > now():
                raise RuleError("Record completion after the slot ends.")
            conn.execute("UPDATE bookings SET status_code='COMPLETED',updated_at_utc=?,version=version+1 WHERE id=?", (ts,key))
        else:
            if at(s,"start_min") <= now():
                raise RuleError("The slot has started and its booking can no longer be changed.")
            if action == "cancel":
                conn.execute("""UPDATE bookings SET status_code='CANCELLED',updated_at_utc=?,cancelled_at_utc=?,
                    version=version+1 WHERE id=?""",(ts,ts,key))
            elif action == "reschedule":
                target = number(target, "target slot")
                if target == s["id"]:
                    return
                check_place(target, identity(b["user_id"]), key)
                conn.execute("UPDATE bookings SET resource_slot_id=?,updated_at_utc=?,version=version+1 WHERE id=?", (target,ts,key))
            elif action == "edit":
                if reason not in REASONS:
                    raise RuleError("Choose a booking reason.", 400)
                if owner_id is not None and actor["role"] != "ADMIN":
                    raise RuleError("Only administrators can change the booking owner.", 403)
                uid = number(owner_id) if owner_id is not None else b["user_id"]
                programme = b["programme_id_at_booking"]
                if uid != b["user_id"]:
                    owner = identity(uid)
                    check_owner_rules(s, owner, key)
                    programme = owner["programme_id"]
                conn.execute("""INSERT INTO booking_edits(booking_id,actor_id,old_owner,new_owner,old_reason,new_reason,changed_at)
                                VALUES(?,?,?,?,?,?,?)""",(key,actor_id,b["user_id"],uid,b["reason_code"],reason,ts))
                conn.execute("""UPDATE bookings SET reason_code=?,user_id=?,programme_id_at_booking=?,
                             updated_at_utc=?,version=version+1 WHERE id=?""",(reason,uid,programme,ts,key))
            elif action == "delete":
                conn.execute("DELETE FROM bookings WHERE id=?", (key,))
            else:
                raise RuleError("Unknown booking action.", 400)
        audit(actor, action.upper(), "booking", key)
