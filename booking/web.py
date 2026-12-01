from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from . import operations as op
from .db import now, one, rows
from .reports import report
from .charts import report_charts
from .rules import RuleError, at, availability, day, identity, lookup, number

bp = Blueprint("web", __name__)


def catalogues():
    return dict(types=rows("SELECT * FROM resource_types ORDER BY id"),
                departments=rows("SELECT * FROM departments ORDER BY name"))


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
    slots=rows("SELECT * FROM slot_details WHERE slot_date=? ORDER BY start_min",(date,))
    available={}
    for s in slots:
        if availability(s) in ("Available","Places available"):
            available[s["resource_id"]]=available.get(s["resource_id"],0)+1
    return render_template("resources.html",items=items,available=available,date=date,moving=moving,**catalogues())


@bp.get("/resources/<int:key>/slots")
def slots(key):
    r=lookup("resources",key)
    date=selected_date()
    moving=move_request()
    items=rows("""SELECT t.*, t.id AS template_id,s.id AS id_on_date,s.capacity,s.course_id,s.used,s.is_open
        FROM time_slots t LEFT JOIN slot_details s ON s.time_slot_id=t.id AND s.slot_date=? AND s.resource_id=?
        ORDER BY t.start_min""",(date,key))
    slots=[{**dict(s),"id":s["id_on_date"],"slot_date":date,"is_active":r["is_active"]} for s in items]
    members=rows("SELECT id,display_name,user_code FROM users WHERE is_active=1 ORDER BY display_name") if g.user["role"]=="ADMIN" else []
    return render_template("slots.html",r=r,date=date,slots=slots,moving=moving,members=members)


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
    if val:=args.get("q"):
        query="(s.resource_name LIKE ? OR s.resource_code LIKE ?"
        params.extend(["%"+val+"%"]*2)
        if g.user["role"]=="ADMIN":
            query+=" OR u.user_code LIKE ? OR u.display_name LIKE ?"
            params.extend(["%"+val+"%"]*2)
        filters.append(query+")")
    source = """ FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id
                 JOIN users u ON u.id=b.user_id WHERE """ + " AND ".join(filters)
    total = one("SELECT count(*)" + source, params)[0]
    pages = max(1, (total + 24) // 25)
    page = min(number(args.get("page", 1), "page"), pages)
    result = rows("""SELECT b.*, s.resource_name,s.resource_code,s.slot_date,s.template,s.start_min,
                   s.end_min,u.display_name""" + source + """ ORDER BY s.slot_date DESC,s.start_min,b.id DESC
                   LIMIT 25 OFFSET ?""", (*params, 25*(page-1)))
    catalogue = rows("SELECT id, name, resource_code FROM resources ORDER BY name") if g.user["role"]=="ADMIN" else []
    page_filters = {name: args[name] for name in ("q", "resource", "date", "template", "status") if args.get(name)}
    return render_template("bookings.html", items=result, at=at, moment=now(), catalogue=catalogue,
                           page_filters=page_filters, return_filters={**page_filters, "page":page},
                           total=total, page=page, pages=pages)


@bp.post("/bookings/<int:key>/<action>")
def change(key,action):
    f=request.form
    if action=="delete" and f.get("confirm")!="yes":
        raise RuleError("Confirm that this future booking was created in error.",400)
    op.change(g.user["id"],key,f.get("version"),action,f.get("target"))
    flash({"cancel":"Booking cancelled.","reschedule":"Booking rescheduled.","complete":"Completion recorded.",
           "delete":"Erroneous booking deleted. The audit record was retained."}[action])
    filters = {name: request.args[name] for name in ("q","resource","date","template","status","page") if request.args.get(name)}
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
            op.save_resource(uid,f,f.get("id") or None)
            flash("Resource saved.")
        return redirect(url_for(".inventory"))
    items=rows("SELECT * FROM resources ORDER BY name")
    edit=lookup("resources",number(request.args["edit"])) if request.args.get("edit") else None
    retire = lookup("resources", number(request.args["retire"])) if request.args.get("retire") else None
    unfinished = op.unfinished_count(retire["id"]) if retire else 0
    return render_template("catalogue.html",items=items,edit=edit,course=False,retire=retire,
                           unfinished=unfinished,**catalogues())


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
        op.edit_slot(uid,s["id"],f.get("capacity"),int(f.get("is_open")=="1"),f.get("course") or None)
        flash("Slot updated.")
        return redirect(url_for(".schedule",date=s["slot_date"],resource=s["resource_id"]))
    date=selected_date()
    catalogue=rows("SELECT * FROM resources ORDER BY name")
    active=[r for r in catalogue if r["is_active"]]
    key=request.args.get("resource") or (active[0]["id"] if active else None)
    slots=rows("SELECT * FROM slot_details WHERE slot_date=? AND resource_id=? ORDER BY start_min",(date,key))
    return render_template("schedule.html",active=active,catalogue=catalogue,resource=str(key),date=date,slots=slots,
             templates=rows("SELECT * FROM time_slots ORDER BY start_min"),courses=rows("SELECT * FROM courses ORDER BY name"),
             at=at,moment=now())


@bp.get("/admin/reports")
def reports():
    uid=admin()["id"]
    args=request.args
    today = now().date()
    start=args.get("start") or (today-timedelta(days=27)).isoformat()
    end=args.get("end") or now().date().isoformat()
    week_start = args.get("week_start") or today.isoformat()
    week_end = args.get("week_end") or (today+timedelta(days=41)).isoformat()
    data=report(uid,start,end,args.get("type",""),args.get("dept",""),week_start,week_end)
    charts = report_charts(data)
    plot_data = [{key: chart[key] for key in ("kind", "labels", "series")} for chart in charts]
    return render_template("reports.html", charts=charts, plot_data=plot_data, start=start, end=end,
                           week_start=week_start, week_end=week_end, **catalogues())
