from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from . import operations as op
from .db import now, one, rows
from .reports import report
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
    if val:=args.get("q"):
        query="(s.resource_name LIKE ? OR s.resource_code LIKE ?"
        params.extend(["%"+val+"%"]*2)
        if g.user["role"]=="ADMIN":
            query+=" OR u.user_code LIKE ? OR u.display_name LIKE ?"
            params.extend(["%"+val+"%"]*2)
        filters.append(query+")")
    result=rows("""SELECT b.*,s.resource_name,s.resource_code,s.slot_date,s.template,s.start_min,s.end_min,u.display_name
        FROM bookings b JOIN slot_details s ON s.id=b.resource_slot_id JOIN users u ON u.id=b.user_id WHERE """
        +" AND ".join(filters)+" ORDER BY s.slot_date DESC,s.start_min,b.id DESC", params)
    return render_template("bookings.html",items=result,at=at,moment=now())


@bp.post("/bookings/<int:key>/<action>")
def change(key,action):
    f=request.form
    if action=="delete" and f.get("confirm")!="yes":
        raise RuleError("Confirm that this future booking was created in error.",400)
    op.change(g.user["id"],key,f.get("version"),action,f.get("target"))
    flash({"cancel":"Booking cancelled.","reschedule":"Booking rescheduled.","complete":"Completion recorded.",
           "delete":"Erroneous booking deleted. The audit record was retained."}[action])
    return redirect(url_for(".bookings"))


@bp.route("/admin/resources",methods=["GET","POST"])
def inventory():
    uid=admin()["id"]
    if request.method=="POST":
        f=request.form
        if f.get("action") in ("retire","restore"):
            action=op.retire_resource(uid,number(f.get("id")),f["action"]=="restore")
            flash({"DELETE":"Unused resource deleted.","DISABLE":"Resource disabled. Its history is retained.","RESTORE":"Resource restored."}[action])
        else:
            op.save_resource(uid,f,f.get("id") or None)
            flash("Resource saved.")
        return redirect(url_for(".inventory"))
    items=rows("SELECT * FROM resources ORDER BY name")
    edit=lookup("resources",number(request.args["edit"])) if request.args.get("edit") else None
    return render_template("catalogue.html",items=items,edit=edit,course=False,**catalogues())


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
    return render_template("catalogue.html",items=rows("SELECT * FROM courses ORDER BY name"),edit=edit,course=True,**catalogues())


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
    start=args.get("start") or (now().date()-timedelta(days=6)).isoformat()
    end=args.get("end") or now().date().isoformat()
    data=report(uid,start,end,args.get("type",""),args.get("dept",""))
    return render_template("reports.html",report=data,start=start,end=end,**catalogues())
