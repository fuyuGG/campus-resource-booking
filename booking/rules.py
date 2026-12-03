from datetime import date, datetime, time, timedelta

from .db import LONDON, now, one

DAILY_PLACE_LIMIT = 3

REASONS = ("Individual study", "Group discussion", "Coursework", "Academic help", "Other")


class RuleError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def capacity_limit(code):
    return {"STUDY":200, "LAB":200, "GROUP":1, "EQUIP":1, "HELP":20}[code]


def required(value, label, limit=160):
    value = (value or "").strip()
    if not value or len(value) > limit:
        raise RuleError(f"Enter a {label} of 1–{limit} characters.", 400)
    return value


def number(value, label="number"):
    try:
        n = int(value)
        if not 1 <= n <= 2147483647:
            raise ValueError
        return n
    except (TypeError, ValueError):
        raise RuleError(f"Enter a positive whole {label}.", 400) from None


def day(value):
    try:
        d = date.fromisoformat(value)
        if d.isoformat() != value or not 1900 <= d.year <= 2200:
            raise ValueError
        return d
    except (TypeError, ValueError):
        raise RuleError("Choose a valid calendar date.", 400) from None


def dates(start, end):
    first, last = day(start), day(end)
    if not 0 <= (last-first).days <= 365:
        raise RuleError("Choose an ordered date range of up to 366 days.", 400)
    return first, last


def at(slot, field):
    return datetime.combine(day(slot["slot_date"]), time.min, LONDON) + timedelta(minutes=slot[field])


def hours(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def availability(slot, moment=None):
    moment = moment or now()
    if not slot["is_active"] or not slot["id"]:
        return "Closed"
    if at(slot, "start_min") <= moment:
        return "Ended" if at(slot, "end_min") <= moment else "In progress"
    if slot["course_id"]:
        return "Teaching allocated"
    if not slot["is_open"]:
        return "Closed"
    if slot["used"] >= slot["capacity"]:
        return "Full"
    return "Places available" if slot["used"] else "Available"


def lookup(table, key):
    # All callers supply a fixed table name, never form input.
    row = one(f"SELECT * FROM {table} WHERE id=?", (key,))
    if row is None:
        raise RuleError("This record could not be found.", 404)
    return row


def can_book_resource(owner, departments):
    """An empty department list means the resource is open to everyone."""
    return not departments or (owner["person_type"] == "STUDENT" and owner["department_id"] in departments)


def identity(user_id, admin=False):
    u = one("SELECT * FROM users WHERE id=? AND is_active=1", (user_id,))
    if u is None or (admin and u["role"] != "ADMIN"):
        raise RuleError("You do not have permission for this action.", 403)
    return u
