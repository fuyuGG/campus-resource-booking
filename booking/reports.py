from collections import Counter
from datetime import timedelta

from .db import db, now, rows
from .rules import dates, day, identity


def report(actor_id, start, end, kind="", department="", resource="", *, upcoming=False):
    conn = db()
    if conn.in_transaction:
        return _report(actor_id,start,end,kind,department,resource,upcoming)
    with conn:
        conn.execute("BEGIN")
        return _report(actor_id,start,end,kind,department,resource,upcoming)


def _report(actor_id,start,end,kind,department,resource,upcoming):
    identity(actor_id, admin=True)
    first, last = dates(start, end)
    moment = now()
    today = moment.date()
    # The same slot selection drives every numerator, denominator and programme group.
    boundary = ("(s.slot_date > ? OR (s.slot_date = ? AND s.start_min > ?))" if upcoming else
                "(s.slot_date < ? OR (s.slot_date = ? AND s.end_min <= ?))")
    scope = """s.slot_date BETWEEN ? AND ? AND (?='' OR s.type_id=?)
               AND (?='' OR s.department_id=?) AND (?='' OR s.resource_id=?) AND """ + boundary
    params = (start,end,kind,kind,department,department,resource,resource,
              today.isoformat(),today.isoformat(),moment.hour*60+moment.minute)
    valid = "b.status_code='BOOKED'" if upcoming else "b.status_code IN ('BOOKED','COMPLETED')"
    slots = rows(f"""SELECT s.*,count(CASE WHEN {valid} THEN 1 END) AS reserved,
                  count(CASE WHEN b.status_code='CANCELLED' THEN 1 END) AS cancelled
                  FROM slot_details s LEFT JOIN bookings b ON b.resource_slot_id=s.id
                  WHERE {scope} GROUP BY s.id ORDER BY s.slot_date,s.start_min""", params)
    busy, templates, cancel_dates, popular = Counter(), Counter(), Counter(), Counter()
    days_from = max(first,today) if upcoming else first
    days_to = last if upcoming else min(last,today)
    weeks = {}
    if upcoming and days_from <= days_to:
        monday = days_from - timedelta(days=days_from.weekday())
        while monday <= days_to:
            weeks[monday.isoformat()] = [0, 0]
            monday += timedelta(days=7)
    daily_open, daily_closed, open_slots = Counter(), Counter(), Counter()
    weekday_slots = [[[0,0] for _ in range(6)] for _ in range(7)]
    d = days_from
    while d <= days_to:
        busy[d.isoformat()] = cancel_dates[d.isoformat()] = 0
        d += timedelta(days=1)
    if slots:
        templates.update({f"S{i}": 0 for i in range(1, 7)})
    totals = dict(valid=0,cancelled=0,places=0,used=0,opened=0,teaching=0,closed=0,full=0,under=0)
    flags=[]
    for s in slots:
        used,cancelled = s["reserved"],s["cancelled"]
        if upcoming:
            d = day(s["slot_date"])
            bucket = weeks[(d-timedelta(days=d.weekday())).isoformat()]
            bucket[0] += used
            bucket[1] += cancelled
        popular[f'{s["resource_code"]} · {s["resource_name"]}']+=used
        busy[s["slot_date"]]+=used
        templates[s["template"]]+=used
        cancel_dates[s["slot_date"]]+=cancelled
        totals["valid"]+=used
        totals["cancelled"]+=cancelled
        if s["course_id"] or not s["is_open"] or (upcoming and not s["is_active"]):
            daily_closed[s["slot_date"]] += s["capacity"]
        if s["course_id"]:
            totals["teaching"]+=1
        elif not s["is_open"] or (upcoming and not s["is_active"]):
            totals["closed"]+=1
        else:
            daily_open[s["slot_date"]] += s["capacity"]
            open_slots[s["resource_code"]] += 1
            cell = weekday_slots[day(s["slot_date"]).weekday()][int(s["template"][1:])-1]
            cell[0] += used
            cell[1] += s["capacity"]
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
    groups = rows(f"""SELECT coalesce(p.name,'Unspecified') AS name,count(*) AS bookings,count(DISTINCT b.user_id) AS people
        FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id JOIN users u ON u.id=b.user_id
        LEFT JOIN programmes p ON p.id=b.programme_id_at_booking
        WHERE u.person_type='STUDENT' AND {valid} AND {scope}
        GROUP BY p.id ORDER BY bookings DESC""", params)
    suppressed=any(g["people"]<5 for g in groups)
    def peaks(counts):
        high=max(counts.values(),default=0)
        return [k for k,v in counts.items() if high and v==high]
    return dict(daily_open=daily_open,daily_closed=daily_closed,open_slots=open_slots,weekday_slots=weekday_slots,
                upcoming=upcoming,resource=resource,totals=totals,popular=popular.most_common(),busy=sorted(busy.items()),
                templates=sorted(templates.items()),cancellations=sorted(cancel_dates.items()),
                peak_days=peaks(busy),peak_templates=peaks(templates),weeks=weeks,flags=flags,
                programmes=[] if suppressed else groups,suppressed=suppressed)
