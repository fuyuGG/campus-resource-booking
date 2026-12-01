from datetime import timedelta

from .db import audit, db, now, one, stamp, write
from .rules import REASONS, RuleError, at, availability, dates, identity, lookup, number, required


def save_resource(actor_id, data, key=None):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        old = lookup("resources", key) if key else None
        kind = lookup("resource_types", data.get("type_id"))
        dept = lookup("departments", data.get("department_id"))
        cap = number(data.get("booking_capacity") or kind["default_capacity"], "capacity")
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
        audit(actor, "SAVE", "resource", key)
        return key


class OutstandingBookings(RuleError):
    pass


def unfinished_count(key):
    return one("""SELECT count(*) FROM bookings b JOIN resource_slots s ON s.id=b.resource_slot_id
               WHERE s.resource_id=? AND b.status_code='BOOKED'""", (key,))[0]


def remove_allocation(actor_id, course_id, slot_id):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        slot = lookup("slot_details", slot_id)
        if slot["course_id"] != course_id:
            raise RuleError("The teaching allocation has changed. Refresh the course to see its current timetable.")
        if at(slot, "start_min") <= now():
            raise RuleError("A teaching allocation cannot be removed after its slot has started.")
        conn.execute("UPDATE resource_slots SET course_id=NULL WHERE id=? AND course_id=?", (slot_id, course_id))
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


def edit_slot(actor_id, key, capacity, is_open, course_id):
    with write() as conn:
        actor = identity(actor_id, admin=True)
        s = lookup("slot_details", key)
        if at(s, "start_min") <= now() or not s["is_active"]:
            raise RuleError("Only future slots of active resources can be changed.")
        cap = number(capacity, "capacity")
        kind = lookup("resource_types", s["type_id"])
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
        conn.execute("UPDATE resource_slots SET capacity=?,is_open=?,course_id=? WHERE id=?",
                     (cap, is_open, course["id"] if course else None, key))
        audit(actor, "EDIT", "slot", key)


class SlotFull(RuleError):
    pass


def check_place(slot_id, uid):
    s = lookup("slot_details", slot_id)
    if one("""SELECT 1 FROM bookings WHERE user_id=? AND resource_slot_id=?
           AND status_code IN ('BOOKED','COMPLETED')""", (uid, slot_id)):
        raise RuleError("This member already holds a place in that slot.")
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
        check_place(slot_id, owner["id"])
        ts = stamp()
        key = conn.execute("""INSERT INTO bookings(resource_slot_id,user_id,created_by_user_id,programme_id_at_booking,
            status_code,reason_code,created_at_utc,updated_at_utc) VALUES(?,?,?,?,'BOOKED',?,?,?)""",
            (slot_id, owner["id"], actor["id"], owner["programme_id"], reason, ts, ts)).lastrowid
        audit(actor, "BOOK", "booking", key)
        return key


def change(actor_id, key, version, action, target=None):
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
            identity(b["user_id"])
            check_place(b["resource_slot_id"], b["user_id"])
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
                check_place(target, b["user_id"])
                conn.execute("UPDATE bookings SET resource_slot_id=?,updated_at_utc=?,version=version+1 WHERE id=?", (target,ts,key))
            elif action == "delete":
                conn.execute("DELETE FROM bookings WHERE id=?", (key,))
            else:
                raise RuleError("Unknown booking action.", 400)
        audit(actor, action.upper(), "booking", key)
