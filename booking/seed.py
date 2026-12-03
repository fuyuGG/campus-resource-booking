from datetime import timedelta, timezone

from .db import now, stamp, write
from .warwick_demo import expand_demo


def seed():
    """Initialise an empty local demo, without changing existing data."""
    with write() as c:
        if c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            expand_demo(c)
            fill_demo_profiles(c)
            return
        c.executemany("INSERT INTO departments VALUES(?,?,?)", [
            (1,"WMG","Warwick Manufacturing Group"),(2,"LIB","Library Services"),(3,"CSC","Computer Science")])
        c.executemany("INSERT INTO programmes VALUES(?,?,?)", [(1,"AI","Applied Artificial Intelligence"),(2,"DS","Data Science")])
        c.executemany("INSERT INTO resource_types VALUES(?,?,?,?,?)", [
            (1,"STUDY","Study room",8,0),(2,"LAB","Computer laboratory",12,0),
            (3,"GROUP","Group workspace",1,1),(4,"EQUIP","Specialist equipment",1,1),(5,"HELP","Academic support",4,0)])
        c.executemany("INSERT INTO time_slots VALUES(?,?,?,?)", [
            (i+1,f"S{i+1}",m,m+120) for i,m in enumerate([540,660,840,960,1080,1200])])
        c.executemany("INSERT INTO booking_statuses VALUES(?,?)", [
            ("BOOKED","Booked"),("CANCELLED","Cancelled"),("COMPLETED","Completed")])
        c.executemany("""INSERT INTO resources(id,resource_code,name,type_id,department_id,location,description,booking_capacity)
                     VALUES(?,?,?,?,?,?,?,?)""", [
            (1,"LIB-204","Quiet Reading Room",1,2,"Library · Floor 2","Individual desks for quiet reading and independent study.",8),
            (2,"CSC-112","North Computing Lab",2,3,"Computing · Room 112","Workstations for programming and data analysis.",12),
            (3,"WMG-G03","Collaboration Studio",3,1,"Learning Hub · G03","One representative reserves the whole room for a group.",1),
            (4,"WMG-E07","Portable Data Logger",4,1,"Equipment Desk · Ground floor","One individually numbered unit for collection.",1),
            (5,"WMG-H01","Python Study Clinic",5,1,"Learning Hub · H01","Tutor-led small-group support. Each reservation covers one participant.",4)])
        c.execute("INSERT INTO courses VALUES(1,'WM9QF-15','Programming for Artificial Intelligence',1,1)")
        c.executemany("""INSERT INTO users(id,user_code,display_name,person_type,role,department_id,programme_id)
                         VALUES(?,?,?,?,?,?,?)""", [
            (1,"DEMO-ADMIN","Alex Morgan","STAFF","ADMIN",1,None),
            (2,"DEMO-STUDENT","Sam Lee","STUDENT","MEMBER",1,1),
            (3,"DEMO-STAFF","Robin Shah","STAFF","MEMBER",3,None),
            *((i,f"DEMO-{i:02}","Demo member "+str(i),"STUDENT","MEMBER",1,1 if i<12 else 2) for i in range(4,19))])
        today = now().date()
        def slot(resource,offset,template,cap,opened=1,course=None):
            return c.execute("""INSERT INTO resource_slots(resource_id,slot_date,time_slot_id,is_open,capacity,course_id)
                VALUES(?,?,?,?,?,?)""",(resource,(today+timedelta(days=offset)).isoformat(),template,opened,cap,course)).lastrowid
        def reserve(s,uid,status,ts):
            c.execute("""INSERT INTO bookings(resource_slot_id,user_id,created_by_user_id,programme_id_at_booking,status_code,
                reason_code,created_at_utc,updated_at_utc,cancelled_at_utc)
                SELECT ?,id,id,programme_id,?,'Coursework',?,?,? FROM users WHERE id=?""",
                (s,status,ts,ts,ts if status=="CANCELLED" else None,uid))
        past = (now()-timedelta(days=2)).astimezone(timezone.utc).isoformat(timespec="seconds")
        early,late = slot(2,-1,1,12),slot(2,-1,2,12)
        slot(2,-1,3,12,course=1)
        slot(2,-1,4,12,opened=0)
        for uid in (2,4,5):
            reserve(early,uid,"COMPLETED",past)
        reserve(early,6,"CANCELLED",past)
        for uid in range(4,16):
            reserve(late,uid,"COMPLETED",past)
        ts = stamp()
        for offset in range(8):
            for r,cap in enumerate((8,12,1,1,4),1):
                for t in range(1,7):
                    s = slot(r,offset,t,cap,opened=int(not (r==4 and t==6)),course=1 if r==2 and t==3 else None)
                    if offset==1 and t==1 and r in (1,3):
                        reserve(s,4 if r==1 else 5,"BOOKED",ts)
        expand_demo(c)
        fill_demo_profiles(c)


def fill_demo_profiles(conn):
    """Fill missing demo fields while preserving existing identifiers and contacts."""
    people = conn.execute("SELECT id,campus_id,email FROM users ORDER BY id").fetchall()
    used_ids = {person["campus_id"].lower() for person in people if person["campus_id"]}
    used_emails = {person["email"].lower() for person in people if person["email"]}
    next_id = 1000000
    for person in people:
        campus_id, email = person["campus_id"], person["email"]
        if campus_id and email:
            continue
        if not campus_id:
            while f"u{next_id:07d}" in used_ids:
                next_id += 1
            if next_id > 9999999:
                raise RuntimeError("No demo campus IDs are available.")
            campus_id = f"u{next_id:07d}"
            used_ids.add(campus_id)
        if not email:
            base = f"campus-user-{person['id']}"
            email = f"{base}@example.invalid"
            suffix = 2
            while email in used_emails:
                email = f"{base}-{suffix}@example.invalid"
                suffix += 1
            used_emails.add(email)
        conn.execute("UPDATE users SET campus_id=?,email=? WHERE id=?", (campus_id,email,person["id"]))
