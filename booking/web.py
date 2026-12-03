from collections import defaultdict
from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from . import operations as op
from .db import now, one, rows
from .reports import report
from .charts import report_charts
from .rules import RuleError, at, availability, can_book_resource, capacity_limit, day, identity, lookup, number

bp = Blueprint("web", __name__)


# Only navigation filters belong in the session. Action IDs, versions and form tokens never do.
BOOKING_FILTERS = ("q", "resource", "date", "template", "status", "pending", "owner_department", "owner_programme")
FILTER_FIELDS = {
    "resources": ("q","type","dept","date","slot","available"), "slots": ("date",),
    "bookings": BOOKING_FILTERS,
    "admin_bookings": BOOKING_FILTERS,
    "schedule": ("resource","date"),
    "reports": ("start","end","type","dept","resource"),
    "upcoming_reports": ("start","end","type","dept","resource"),
}


def filter_key():
    return "/bookings" if request.endpoint == "web.admin_bookings" else request.path


@bp.before_request
def restore_filters():
    if g.user:
        op.complete_ended_bookings()
    endpoint = request.endpoint.rsplit(".", 1)[-1]
    if g.user and request.method == "GET" and endpoint in FILTER_FIELDS and not request.args:
        saved = session.get("filters", {}).get(filter_key())
        if saved:
            return redirect(url_for(request.endpoint, **(request.view_args or {}), **saved))


@bp.after_request
def remember_filters(response):
    endpoint = request.endpoint.rsplit(".", 1)[-1]
    fields = FILTER_FIELDS.get(endpoint)
    report_page = endpoint in ("reports", "upcoming_reports")
    if (g.get("user") and fields and request.method == "GET" and response.status_code == 200
            and "move" not in request.args and (request.args or report_page)):
        if report_page:
            session["report_tab"] = endpoint
        values = {k:request.args[k][:160] for k in fields if request.args.get(k)}
        saved = dict(session.get("filters", {}))
        saved[filter_key()] = values
        slot_keys = [k for k in saved if k.endswith("/slots")]
        for old in slot_keys[:-8]:
            del saved[old]
        session["filters"] = saved
    return response


def catalogues():
    return dict(capacity_limit=capacity_limit,types=rows("SELECT * FROM resource_types ORDER BY id"),
                departments=rows("SELECT * FROM departments ORDER BY name"))


def resource_booking_departments():
    scopes = defaultdict(set)
    for row in rows("SELECT resource_id,department_id FROM resource_booking_departments"):
        scopes[row["resource_id"]].add(row["department_id"])
    return scopes


def selected_date():
    return day(request.args.get("date") or (now().date()+timedelta(days=1)).isoformat()).isoformat()


def admin():
    return identity(g.user["id"],admin=True)


def move_request():
    if not request.args.get("move"):
        return None
    booking = lookup("bookings", number(request.args["move"]))
    if booking["user_id"] != g.user["id"] and g.user["role"]!="ADMIN":
        raise RuleError("You can only move your own bookings.",403)
    if booking["status_code"]!="BOOKED":
        raise RuleError("This reservation is no longer booked.")
    version = number(request.args.get("version"),"version")
    if booking["version"]!=version:
        raise RuleError("This booking has changed. Reopen the bookings page.")
    return booking


@bp.route("/",methods=["GET","POST"])
def entry():
    if request.method=="POST":
        key = number(request.form.get("persona"))
        if key not in (1,2,3):
            raise RuleError("Choose a listed demo profile.",400)
        identity(key)
        session.clear()
        session["uid"]=key
        return redirect(url_for(".resources"))
    if g.user:
        return redirect(url_for(".resources"))
    return render_template("entry.html")


@bp.post("/sign-out")
def signout():
    session.clear()
    return redirect(url_for(".entry"))


@bp.get("/resources")
def resources():
    date = selected_date()
    args = request.args
    moving = move_request()
    items=rows("""SELECT r.*,t.name AS kind,t.code AS kind_code,d.name AS dept FROM resources r
        JOIN resource_types t ON t.id=r.type_id JOIN departments d ON d.id=r.department_id
        WHERE (?='ADMIN' OR r.is_active=1) AND (?='' OR r.type_id=?) AND (?='' OR r.department_id=?)
        AND (r.name LIKE ? OR r.resource_code LIKE ?) ORDER BY r.type_id,r.name""",
        (g.user["role"],args.get("type",""),args.get("type",""),args.get("dept",""),args.get("dept",""),
        "%"+args.get("q","")+"%","%"+args.get("q","")+"%"))
    if moving or g.user["role"] != "ADMIN":
        owner = identity(moving["user_id"]) if moving else g.user
        scopes = resource_booking_departments()
        items = [item for item in items if can_book_resource(owner, scopes.get(item["id"]))]
    slots=rows("SELECT * FROM slot_details WHERE slot_date=? ORDER BY start_min",(date,))
    selected = args.get("slot","")
    templates = rows("SELECT * FROM time_slots ORDER BY start_min")
    if selected and selected not in {t["code"] for t in templates}:
        raise RuleError("Choose a valid time slot.",400)
    remaining = {}
    available={}
    for s in slots:
        if availability(s) in ("Available","Places available"):
            if selected == s["template"]:
                remaining[s["resource_id"]] = s["capacity"]-s["used"]
            available[s["resource_id"]]=available.get(s["resource_id"],0)+1
    if args.get("available") == "1":
        matches = remaining if selected else available
        items = [r for r in items if r["id"] in matches]
    return render_template("resources.html",selected=selected,remaining=remaining,templates=templates,items=items,available=available,date=date,moving=moving,**catalogues())


@bp.get("/resources/<int:key>/slots")
def slots(key):
    r=lookup("resources",key)
    date=selected_date()
    moving=move_request()
    items=rows("""SELECT t.*, t.id AS template_id,s.id AS id_on_date,s.capacity,s.course_id,s.used,s.is_open
        FROM time_slots t LEFT JOIN slot_details s ON s.time_slot_id=t.id AND s.slot_date=? AND s.resource_id=?
        ORDER BY t.start_min""",(date,key))
    slots=[{**dict(s),"id":s["id_on_date"],"slot_date":date,"is_active":r["is_active"]} for s in items]
    departments = resource_booking_departments().get(key)
    members = []
    if g.user["role"] == "ADMIN" and moving is None:
        members = [member for member in rows("SELECT * FROM users WHERE is_active=1 ORDER BY display_name")
                   if can_book_resource(member, departments)]
        can_reserve = bool(members)
    else:
        owner = identity(moving["user_id"]) if moving else g.user
        can_reserve = can_book_resource(owner, departments)
    return render_template("slots.html",r=r,date=date,slots=slots,moving=moving,members=members,
                           can_reserve=can_reserve)


@bp.post("/bookings")
def book():
    f=request.form
    key=op.book(g.user["id"],number(f.get("slot_id")),f.get("reason"),f.get("owner") or None)
    flash(f"Booking #{key} confirmed.")
    return redirect(url_for(".bookings"))


@bp.get("/admin/bookings")
def admin_bookings():
    admin()
    return bookings()


@bp.get("/bookings")
def bookings():
    args=request.args
    filters=["1=1"]
    params=[]
    if g.user["role"]!="ADMIN":
        filters.append("b.user_id=?")
        params.append(g.user["id"])
    for param,col in (("date","s.slot_date"),("template","s.template"),("status","b.status_code")):
        if val:=args.get(param):
            if param=="date":
                day(val)
            filters.append(col+"=?")
            params.append(val)
    resource_id = args.get("resource")
    if resource_id:
        filters.append("s.resource_id=?")
        params.append(number(resource_id))
    if args.get("pending") == "1":
        moment = now()
        filters.append("b.status_code='BOOKED' AND (s.slot_date>? OR (s.slot_date=? AND s.end_min>?))")
        params.extend((moment.date().isoformat(),moment.date().isoformat(),moment.hour*60+moment.minute))
    is_admin = g.user["role"] == "ADMIN"
    if is_admin:
        for param, column in (("owner_department", "u.department_id"), ("owner_programme", "u.programme_id")):
            if value := args.get(param):
                filters.append(column + "=?")
                params.append(number(value))
    search = args.get("q","").strip()
    digits = search.removeprefix("#")
    if digits.isascii() and digits.isdecimal():
        filters.append("b.id=?")
        params.append(digits.lstrip("0") or "0")
    elif val:=search:
        query="(s.resource_name LIKE ? OR s.resource_code LIKE ?"
        params.extend(["%"+val+"%"]*2)
        if is_admin:
            query += " OR u.user_code LIKE ? OR u.display_name LIKE ? OR u.campus_id LIKE ? OR u.email LIKE ? OR d.name LIKE ? OR p.name LIKE ?"
            params.extend(["%"+val+"%"]*6)
        filters.append(query+")")
    source = """ FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id
                 JOIN users u ON u.id=b.user_id JOIN departments d ON d.id=u.department_id
                 LEFT JOIN programmes p ON p.id=u.programme_id WHERE """ + " AND ".join(filters)
    total = one("SELECT count(*)" + source, params)[0]
    pages = max(1, (total + 24) // 25)
    page = min(number(args.get("page", 1), "page"), pages)
    profile_columns = ", u.email,u.campus_id,d.name AS owner_department,p.name AS owner_programme" if is_admin else ""
    result = rows("""SELECT b.*, s.resource_name,s.resource_code,s.slot_date,s.template,s.start_min,
                   s.end_min,u.display_name""" + profile_columns + source + """ ORDER BY s.slot_date DESC,s.start_min,b.id DESC
                   LIMIT 25 OFFSET ?""", (*params, 25*(page-1)))
    catalogue = rows("SELECT id, name, resource_code FROM resources ORDER BY name") if g.user["role"]=="ADMIN" else []
    page_filters = {name: args[name] for name in BOOKING_FILTERS if args.get(name)}
    owner_departments = rows("SELECT id,name FROM departments ORDER BY name") if is_admin else []
    owner_programmes = rows("SELECT id,name FROM programmes ORDER BY name") if is_admin else []
    owners = rows("SELECT id,user_code,display_name FROM users WHERE is_active=1 ORDER BY display_name") if g.user["role"]=="ADMIN" else []
    return render_template("bookings.html", owners=owners,items=result, at=at, moment=now(), catalogue=catalogue,
                           page_filters=page_filters, return_filters={**page_filters, "page":page},
                           owner_departments=owner_departments,owner_programmes=owner_programmes,
                           total=total, page=page, pages=pages)


@bp.post("/bookings/<int:key>/<action>")
def change(key,action):
    f=request.form
    if action == "restore" and f.get("confirm") != "restore":
        raise RuleError("Confirm the booking restoration first.", 400)
    if action == "cancel" and f.get("confirm") != "cancel":
        raise RuleError("Confirm the booking cancellation first.", 400)
    if action=="delete" and f.get("confirm")!="yes":
        raise RuleError("Confirm that this future booking was created in error.",400)
    filters = {name: request.args[name] for name in (*BOOKING_FILTERS, "page") if request.args.get(name)}
    try:
        op.change(g.user["id"],key,f.get("version"),action,f.get("target"),reason=f.get("reason"),owner_id=f.get("owner"))
    except RuleError as error:
        if action != "restore" or error.status != 409:
            raise
        message = "The original slot is full. The booking remains cancelled." if isinstance(error, op.SlotFull) else str(error)
        flash(f"Booking #{key}: {message}", "error-toast")
    else:
        flash({"edit":"Booking details updated.","cancel":"Booking cancelled.","reschedule":"Booking rescheduled.","complete":"Completion recorded.",
               "restore":f"Booking #{key} restored to its original slot.",
               "delete":"Erroneous booking deleted. The audit record was retained."}[action])
    return redirect(url_for(".bookings", **filters))


@bp.route("/admin/resources",methods=["GET","POST"])
def inventory():
    uid=admin()["id"]
    if request.method=="POST":
        f=request.form
        if f.get("action") in ("retire","restore"):
            key = number(f.get("id"))
            try:
                action=op.retire_resource(uid,key,f["action"]=="restore")
            except op.OutstandingBookings:
                return redirect(url_for(".inventory", retire=key))
            flash({"DELETE":"Unused resource deleted.","DISABLE":"Resource disabled. Its history is retained.","RESTORE":"Resource restored."}[action])
        else:
            op.save_resource(uid,f,f.get("id") or None, allowed_departments=f.getlist("allowed_departments") if "booking_scope" in f else None)
            flash("Resource saved.")
        return redirect(url_for(".inventory"))
    items=rows("SELECT * FROM resources ORDER BY name")
    edit=lookup("resources",number(request.args["edit"])) if request.args.get("edit") else None
    retire = lookup("resources", number(request.args["retire"])) if request.args.get("retire") else None
    unfinished = op.unfinished_count(retire["id"]) if retire else 0
    return render_template("catalogue.html",items=items,edit=edit,course=False,retire=retire,
                           unfinished=unfinished,scopes=resource_booking_departments(),**catalogues())


@bp.route("/admin/courses",methods=["GET","POST"])
def courses():
    uid=admin()["id"]
    if request.method=="POST":
        f=request.form
        if f.get("action")=="toggle":
            op.toggle_course(uid,number(f.get("id")))
        else:
            op.save_course(uid,f,f.get("id") or None)
        flash("Course catalogue updated.")
        return redirect(url_for(".courses"))
    edit=lookup("courses",number(request.args["edit"])) if request.args.get("edit") else None
    allocations = rows("""SELECT * FROM slot_details WHERE course_id=?
        ORDER BY (slot_date>=?) DESC,slot_date,start_min,resource_code""", (edit["id"],now().date().isoformat())) if edit else []
    return render_template("catalogue.html",items=rows("SELECT * FROM courses ORDER BY name"),edit=edit,course=True,
                           allocations=allocations,at=at,moment=now(),**catalogues())


@bp.post("/admin/courses/<int:key>/allocations/<int:slot_id>/remove")
def remove_allocation(key, slot_id):
    uid = admin()["id"]
    if request.form.get("confirm") != "remove":
        raise RuleError("Confirm removal of this teaching allocation.", 400)
    op.remove_allocation(uid, key, slot_id)
    flash("Teaching allocation removed. The slot keeps its opening and capacity settings.")
    return redirect(url_for(".courses", edit=key))


@bp.route("/admin/schedule",methods=["GET","POST"])
def schedule():
    uid=admin()["id"]
    if request.method=="POST":
        f=request.form
        if f.get("action")=="publish":
            n=op.publish(uid,f.getlist("resources"),f.get("start"),f.get("end"),f.getlist("templates"))
            flash(f"{n} new slots published.")
            return redirect(url_for(".schedule",date=f["start"],resource=f.getlist("resources")[0]))
        s=lookup("resource_slots",number(f.get("id")))
        try:
            op.edit_slot(uid,s["id"],f.get("capacity"),int(f.get("is_open")=="1"),f.get("course") or None,
                         version=number(f.get("version"),"schedule version"))
        except op.StaleSchedule as error:
            flash(str(error),"error-toast")
        else:
            flash("Slot updated.")
        return redirect(url_for(".schedule",date=s["slot_date"],resource=s["resource_id"]))
    date=selected_date()
    catalogue=rows("SELECT * FROM resources ORDER BY name")
    active=[r for r in catalogue if r["is_active"]]
    key=request.args.get("resource") or (active[0]["id"] if active else None)
    slots=rows("""SELECT s.*,t.code AS type_code FROM slot_details s JOIN resource_types t ON t.id=s.type_id
               WHERE s.slot_date=? AND s.resource_id=? ORDER BY s.start_min""",(date,key))
    return render_template("schedule.html",capacity_limit=capacity_limit,active=active,catalogue=catalogue,resource=str(key),date=date,slots=slots,
             templates=rows("SELECT * FROM time_slots ORDER BY start_min"),courses=rows("SELECT * FROM courses ORDER BY name"),
             at=at,moment=now())


@bp.get("/admin/reports")
def reports():
    return reports_page(upcoming=False)


@bp.get("/admin/reports/upcoming")
def upcoming_reports():
    return reports_page(upcoming=True)


def reports_page(upcoming):
    uid = admin()["id"]
    args = request.args
    today = now().date()
    start = args.get("start") or (today if upcoming else today-timedelta(days=27)).isoformat()
    end = args.get("end") or (today+timedelta(days=41) if upcoming else today).isoformat()
    resource = args.get("resource", "")
    data = report(uid,start,end,args.get("type",""),args.get("dept",""),resource,upcoming=upcoming)
    weekday_names = ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")
    matrix = data["weekday_slots"]
    day_totals = [sum(booked for booked,capacity in row) for row in matrix]
    peak = max(day_totals)
    busiest = [name for name,total in zip(weekday_names,day_totals) if peak and total==peak]
    scale = max(booked for row in matrix for booked,capacity in row) or 1
    charts = report_charts(data)
    plot_data = [{key: chart[key] for key in ("kind","labels","series")} for chart in charts]
    catalogue = rows("SELECT id,name,location,resource_code FROM resources ORDER BY location,name")
    target = ".reports" if upcoming else ".upcoming_reports"
    other_url = url_for(target)
    if other_url not in session.get("filters", {}):
        other_url = url_for(target, **{k:args[k] for k in ("type","dept","resource") if args.get(k)})
    return render_template("reports.html", charts=charts,plot_data=plot_data,start=start,end=end,upcoming=upcoming,
                           other_url=other_url,catalogue=catalogue,weekday_slots=matrix,weekday_names=weekday_names,day_totals=day_totals,
                           busiest=busiest,peak=peak,heat_scale=scale,**catalogues())
