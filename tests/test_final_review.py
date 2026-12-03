from contextlib import closing
import sqlite3
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from booking import create_app, operations as op
from booking.charts import report_charts
from booking.db import LONDON, db, one, rows
from booking.reports import report
from booking.rules import RuleError


class FinalReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = folder.name + "/demo.db"
        self.app = create_app(dict(DATABASE=self.path, SECRET_KEY="tests", TESTING=True,
            CLOCK=lambda:datetime(2026,12,1,8,tzinfo=LONDON)))
        ctx = self.app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.day = "2026-12-22"
        op.publish(1,[1,2],self.day,self.day,[1,2])
        self.a,self.b,self.c,self.d = [r[0] for r in rows(
            "SELECT id FROM resource_slots WHERE slot_date=? AND resource_id IN (1,2) ORDER BY resource_id,time_slot_id",(self.day,))]
        self.client = self.app.test_client()

    def login(self, uid):
        with self.client.session_transaction() as session:
            session["uid"],session["csrf"] = uid,"test"

    def test_overlap_create_proxy_move_restore_and_transfer(self):
        key = op.book(2,self.a,"Other")
        for actor,owner in [(2,None),(1,2)]:
            with self.assertRaisesRegex(RuleError,"Silent Study Room.*09:00.*11:00"):
                op.book(actor,self.c,"Other",owner)
        later = op.book(1,self.b,"Other",2)
        with self.assertRaises(RuleError):
            op.change(1,later,1,"reschedule",self.c)
        op.change(1,key,1,"reschedule",self.c)
        op.change(2,key,2,"cancel")
        another = op.book(1,self.a,"Other",2)
        with self.assertRaisesRegex(RuleError,"Silent Study Room"):
            op.change(1,key,3,"restore")
        third = op.book(3,self.c,"Other")
        with self.assertRaises(RuleError):
            op.change(1,third,1,"edit",reason="Coursework",owner_id=2)
        with self.assertRaises(RuleError):
            op.change(3,third,1,"edit",reason="Other",owner_id=2)
        op.change(2,another,1,"cancel")
        op.change(3,third,1,"edit",reason="Academic help")
        op.change(1,third,2,"edit",reason="Coursework",owner_id=2)
        self.assertEqual(tuple(one("SELECT old_owner,new_owner,old_reason,new_reason FROM booking_edits WHERE booking_id=? ORDER BY id DESC",(third,))),
                         (3,2,"Academic help","Coursework"))
        b = one("SELECT * FROM bookings WHERE id=?",(third,))
        self.assertEqual((b["programme_id_at_booking"],b["created_by_user_id"],b["resource_slot_id"]),(1,3,self.c))

    def test_stale_form_and_type_limits(self):
        self.login(1)
        form = dict(csrf="test",id=self.a,version=1,capacity=200,is_open="0")
        self.client.post("/admin/schedule",data=form)
        form.update(capacity=10,is_open="1")
        page = self.client.post("/admin/schedule",data=form,follow_redirects=True)
        self.assertIn(b"Schedule updated",page.data)
        self.assertEqual(tuple(one("SELECT capacity,is_open,version FROM resource_slots WHERE id=?",(self.a,))),(200,0,2))
        for key in (self.a,self.c):
            op.edit_slot(1,key,200,1,None)
            with self.assertRaises(RuleError):
                op.edit_slot(1,key,201,1,None)
        for kind,limit in [(1,200),(2,200),(3,1),(4,1),(5,20)]:
            data=dict(resource_code=f"BOUND-{kind}",name="QA",location="QA",type_id=kind,department_id=1,booking_capacity=limit)
            key=op.save_resource(1,data)
            data["booking_capacity"]+=1
            with self.assertRaises(RuleError):
                op.save_resource(1,data,key)

    def test_directory_id_search_and_member_isolation(self):
        self.login(2)
        op.edit_slot(1,self.c,12,0,None)
        page=self.client.get(f"/resources?date={self.day}&type=2&slot=S1&available=1")
        self.assertNotIn(b"R0.39 Computing Lab",page.data)
        page=self.client.get(f"/resources?date={self.day}&type=2&slot=S2&available=1")
        self.assertIn(b"S2",page.data)
        self.assertIn(b"12 places left",page.data)
        self.assertIn(b"#S2",page.data)
        key=op.book(2,self.a,"Other")
        for q in (str(key),"#"+str(key)):
            result=self.client.get("/bookings",query_string={"q":q})
            self.assertIn(b"1 results",result.data)
            self.assertIn(b"Edit booking",result.data)
        self.login(3)
        self.assertIn(b"0 results",self.client.get("/bookings",query_string={"q":str(key)}).data)

    def test_supply_and_weekday(self):
        op.edit_slot(1,self.b,8,0,None)
        op.book(2,self.a,"Other")
        data=report(1,self.day,"2026-12-23",resource="1",upcoming=True)
        demand=next(c for c in report_charts(data) if c["title"]=="Demand by date")
        self.assertEqual(demand["labels"],[self.day,"2026-12-23 · Not open"])
        self.assertEqual([s["values"] for s in demand["series"]],[[1,0],[7,0],[8,0]])
        self.assertEqual(data["weekday_slots"][1][0],[1,8])
        self.assertEqual(data["weekday_slots"][1][1],[0,0])

    def test_report_snapshot_during_committed_cancellation(self):
        db().execute("PRAGMA journal_mode=WAL")
        users=[2,4,5,6,7,8]
        keys=[op.book(1,self.a,"Other",uid) for uid in users]
        def interleave(sql,args=()):
            result=rows(sql,args)
            if "GROUP BY s.id" in sql:
                with closing(sqlite3.connect(self.path)) as writer, writer:
                    writer.execute("UPDATE bookings SET status_code='CANCELLED' WHERE id=?",(keys[0],))
            return result
        with patch("booking.reports.rows",side_effect=interleave):
            before=report(1,self.day,self.day,resource="1",upcoming=True)
        after=report(1,self.day,self.day,resource="1",upcoming=True)
        for data,valid,cancelled in [(before,6,0),(after,5,1)]:
            self.assertEqual((data["totals"]["valid"],data["totals"]["cancelled"]),(valid,cancelled))
            self.assertEqual(sum(g["bookings"] for g in data["programmes"]),valid)
