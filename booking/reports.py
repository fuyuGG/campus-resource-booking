from collections import Counter
from datetime import timedelta

from .db import now, rows
from .rules import at, dates, identity


def report(actor_id, start, end, kind="", department=""):
    identity(actor_id, admin=True)
    first,last = dates(start,end)
    results = rows("""SELECT s.*, coalesce(b.cancelled,0) AS cancelled
        FROM slot_details s LEFT JOIN (
          SELECT resource_slot_id,count(*) AS cancelled FROM bookings WHERE status_code='CANCELLED'
          GROUP BY resource_slot_id
        ) b ON s.id=b.resource_slot_id WHERE s.slot_date BETWEEN ? AND ?
        AND (?='' OR s.type_id=?) AND (?='' OR s.department_id=?) ORDER BY s.slot_date,s.start_min""",
        (start,end,kind,kind,department,department))
    moment = now()
    slots = [s for s in results if at(s,"end_min") <= moment]
    popular,busy,templates,cancel_dates = Counter(),Counter(),Counter(),Counter()
    weeks = {}
    monday = first - timedelta(days=first.weekday())
    while monday<=last:
        weeks[monday.isoformat()] = [0,0]
        monday+=timedelta(days=7)
    totals = dict(valid=0,cancelled=0,places=0,used=0,opened=0,teaching=0,closed=0,full=0,under=0)
    flags=[]
    for s in slots:
        used,cancelled = s["used"],s["cancelled"]
        popular[f'{s["resource_code"]} · {s["resource_name"]}']+=used
        busy[s["slot_date"]]+=used
        templates[s["template"]]+=used
        cancel_dates[s["slot_date"]]+=cancelled
        d=at(s,"start_min").date()
        week=weeks[(d-timedelta(days=d.weekday())).isoformat()]
        week[0]+=used
        week[1]+=cancelled
        totals["valid"]+=used
        totals["cancelled"]+=cancelled
        if s["course_id"]:
            totals["teaching"]+=1
        elif not s["is_open"]:
            totals["closed"]+=1
        else:
            totals["opened"]+=1
            totals["places"]+=s["capacity"]
            totals["used"]+=used
            flag = "Full" if used==s["capacity"] else ("Under 25%" if used*4<s["capacity"] else "")
            if flag:
                totals["full" if flag=="Full" else "under"]+=1
                flags.append((s["slot_date"],s["template"],s["resource_code"],used,s["capacity"],flag))
    n=totals["valid"]+totals["cancelled"]
    totals["utilisation"]=100*totals["used"]/totals["places"] if totals["places"] else None
    totals["cancellation_rate"]=100*totals["cancelled"]/n if n else None
    groups = rows("""SELECT coalesce(p.name,'Unspecified') AS name,count(*) AS bookings,count(DISTINCT b.user_id) AS people
        FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id JOIN users u ON u.id=b.user_id
        LEFT JOIN programmes p ON p.id=b.programme_id_at_booking
        WHERE u.person_type='STUDENT' AND b.status_code IN ('BOOKED','COMPLETED')
        AND s.slot_date BETWEEN ? AND ? AND (s.slot_date<? OR (s.slot_date=? AND s.end_min<=?))
        AND (?='' OR s.type_id=?) AND (?='' OR s.department_id=?) GROUP BY p.id ORDER BY bookings DESC""",
        (start,end,moment.date().isoformat(),moment.date().isoformat(),moment.hour*60+moment.minute,kind,kind,department,department))
    suppressed=any(g["people"]<5 for g in groups)
    def peaks(counts):
        high=max(counts.values(),default=0)
        return [k for k,v in counts.items() if high and v==high]
    return dict(totals=totals,popular=popular.most_common(),busy=sorted(busy.items()),
                templates=sorted(templates.items()),cancellations=sorted(cancel_dates.items()),
                peak_days=peaks(busy),peak_templates=peaks(templates),weeks=weeks,flags=flags,
                programmes=[] if suppressed else groups,suppressed=suppressed)
