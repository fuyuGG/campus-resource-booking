CREATE TABLE IF NOT EXISTS departments (
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS programmes (
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS resource_types (
 id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 default_capacity INTEGER NOT NULL CHECK(default_capacity>0), exclusive INTEGER NOT NULL CHECK(exclusive IN (0,1))
);
CREATE TABLE IF NOT EXISTS resources (
 id INTEGER PRIMARY KEY AUTOINCREMENT, resource_code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
 type_id INTEGER NOT NULL REFERENCES resource_types, department_id INTEGER NOT NULL REFERENCES departments,
 location TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', booking_capacity INTEGER NOT NULL CHECK(booking_capacity>0),
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE TABLE IF NOT EXISTS resource_booking_departments (
 resource_id INTEGER NOT NULL REFERENCES resources ON DELETE CASCADE,
 department_id INTEGER NOT NULL REFERENCES departments,
 PRIMARY KEY(resource_id,department_id)
);
CREATE TABLE IF NOT EXISTS courses (
 id INTEGER PRIMARY KEY AUTOINCREMENT, course_code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
 department_id INTEGER NOT NULL REFERENCES departments, is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE TABLE IF NOT EXISTS time_slots (
 id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, start_min INTEGER NOT NULL, end_min INTEGER NOT NULL,
 CHECK(0<=start_min AND start_min<end_min AND end_min<=1440)
);
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, user_code TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
 person_type TEXT NOT NULL CHECK(person_type IN ('STAFF','STUDENT')), role TEXT NOT NULL CHECK(role IN ('MEMBER','ADMIN')),
 department_id INTEGER NOT NULL REFERENCES departments, programme_id INTEGER REFERENCES programmes,
 campus_id TEXT, email TEXT,
 is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))
);
CREATE TABLE IF NOT EXISTS resource_slots (
 id INTEGER PRIMARY KEY, resource_id INTEGER NOT NULL REFERENCES resources, slot_date TEXT NOT NULL,
 time_slot_id INTEGER NOT NULL REFERENCES time_slots, is_open INTEGER NOT NULL CHECK(is_open IN (0,1)),
 capacity INTEGER NOT NULL CHECK(capacity>0), course_id INTEGER REFERENCES courses,
 UNIQUE(resource_id,slot_date,time_slot_id)
);
CREATE TABLE IF NOT EXISTS booking_edits (
 id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL, actor_id INTEGER NOT NULL REFERENCES users,
 old_owner INTEGER NOT NULL REFERENCES users, new_owner INTEGER NOT NULL REFERENCES users,
 old_reason TEXT NOT NULL, new_reason TEXT NOT NULL, changed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booking_statuses (code TEXT PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bookings (
 id INTEGER PRIMARY KEY AUTOINCREMENT, resource_slot_id INTEGER NOT NULL REFERENCES resource_slots,
 user_id INTEGER NOT NULL REFERENCES users, created_by_user_id INTEGER NOT NULL REFERENCES users,
 programme_id_at_booking INTEGER REFERENCES programmes, status_code TEXT NOT NULL REFERENCES booking_statuses,
 reason_code TEXT NOT NULL CHECK(reason_code IN ('Individual study','Group discussion','Coursework','Academic help','Other')),
 created_at_utc TEXT NOT NULL, updated_at_utc TEXT NOT NULL, cancelled_at_utc TEXT,
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>=1)
);
CREATE TABLE IF NOT EXISTS audit_events (
 id INTEGER PRIMARY KEY, actor_user_id INTEGER NOT NULL REFERENCES users, action TEXT NOT NULL,
 target_type TEXT NOT NULL, target_id INTEGER NOT NULL, occurred_at_utc TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS booking_place ON bookings(user_id,resource_slot_id)
 WHERE status_code IN ('BOOKED','COMPLETED');
CREATE INDEX IF NOT EXISTS schedule_dates ON resource_slots(slot_date,resource_id);
CREATE INDEX IF NOT EXISTS slot_usage ON bookings(resource_slot_id,status_code);
CREATE INDEX IF NOT EXISTS member_history ON bookings(user_id,status_code);
CREATE VIEW IF NOT EXISTS slot_details AS
 SELECT s.*, r.resource_code,r.name AS resource_name,r.is_active,r.type_id,r.department_id,
 t.code AS template,t.start_min,t.end_min,
 (SELECT count(*) FROM bookings b WHERE b.resource_slot_id=s.id AND b.status_code IN ('BOOKED','COMPLETED')) AS used
 FROM resource_slots s JOIN resources r ON r.id=s.resource_id JOIN time_slots t ON t.id=s.time_slot_id;

CREATE TABLE IF NOT EXISTS demo_releases (
    name TEXT PRIMARY KEY,
    installed_at_utc TEXT NOT NULL
);
