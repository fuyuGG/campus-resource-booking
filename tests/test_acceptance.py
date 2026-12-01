import re
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta

from booking import create_app
from booking import operations as op
from booking.db import LONDON, db, one, rows
from booking.reports import report
from booking.rules import RuleError, availability


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = datetime(2026,12,1,8,tzinfo=LONDON)
        self.app = create_app({"DATABASE":self.tmp.name+"/test.db","SECRET_KEY":"test","CLOCK":lambda:self.clock,"TESTING":True})
        ctx=self.app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.day="2026-12-02"
        self.client=self.app.test_client()

    def slot(self,r=5,t=1):
        return one("SELECT * FROM slot_details WHERE resource_id=? AND time_slot_id=? AND slot_date=?",(r,t,self.day))

    def login(self,persona):
        token=self.form_token(self.client.get("/"))
        self.client.post("/",data={"csrf":token,"persona":persona})
        return self.form_token(self.client.get("/resources"))

    @staticmethod
    def form_token(response):
        return re.search(rb'name="csrf" value="([^"]+)"',response.data).group(1).decode()

    def test_capacity_lifecycle(self):
        s=self.slot()
        self.assertEqual(availability(s),"Available")
        keys=[op.book(uid,s["id"],"Academic help") for uid in (2,3,4,5)]
        self.assertEqual(availability(self.slot()),"Full")
        with self.assertRaisesRegex(RuleError,"Full"):
            op.book(6,s["id"],"Coursework")
        op.change(2,keys[0],1,"cancel")
        self.assertEqual(availability(self.slot()),"Places available")
        self.assertEqual(self.slot()["capacity"]-self.slot()["used"],1)
        op.book(2,s["id"],"Academic help")
        self.assertEqual(self.slot()["used"],4)

    def test_blocked_states_and_historical_changes(self):
        for s in (self.slot(2,3),self.slot(4,6)):
            with self.assertRaises(RuleError):
                op.book(2,s["id"],"Other")
        s=self.slot()
        op.book(2,s["id"],"Other")
        for opened,course in [(0,None),(1,1)]:
            with self.assertRaises(RuleError):
                op.edit_slot(1,s["id"],4,opened,course)
        self.clock=datetime(2026,12,2,9,tzinfo=LONDON)
        self.assertEqual(availability(self.slot()),"In progress")
        with self.assertRaises(RuleError):
            op.edit_slot(1,s["id"],4,1,None)
        with self.assertRaises(RuleError):
            op.book(3,s["id"],"Other")

    def test_course_removal_preserves_closure(self):
        s=self.slot()
        op.edit_slot(1,s["id"],1,0,1)
        self.assertEqual(availability(self.slot()),"Teaching allocated")
        op.edit_slot(1,s["id"],1,0,None)
        self.assertEqual(availability(self.slot()),"Closed")

    def test_catalogue_capacity_and_retirement(self):
        s=self.slot()
        op.book(2,s["id"],"Other")
        op.book(3,s["id"],"Other")
        with self.assertRaises(RuleError):
            op.edit_slot(1,s["id"],1,1,None)
        with self.assertRaises(RuleError):
            op.retire_resource(1,5)
        r=dict(one("SELECT * FROM resources WHERE id=5"))
        r["booking_capacity"]=3
        op.save_resource(1,r,5)
        self.assertEqual(self.slot()["capacity"],4)
        op.publish(1,[5],"2027-01-01","2027-01-02",[1])
        self.assertEqual(one("SELECT capacity FROM resource_slots WHERE slot_date='2027-01-01' AND resource_id=5")[0],3)
        r["resource_code"]="TEMP-1"
        unused=op.save_resource(1,r)
        self.assertEqual(op.retire_resource(1,unused),"DELETE")
        self.assertEqual(op.retire_resource(1,4),"DISABLE")
        with self.assertRaises(RuleError):
            op.book(2,self.slot(4)["id"],"Other")
        self.assertEqual(op.retire_resource(1,4,restore=True),"RESTORE")
        with self.assertRaises(RuleError):
            op.edit_slot(1,self.slot(4)["id"],2,1,None)

    def test_ownership_admin_completion_and_delete(self):
        key=op.book(1,self.slot()["id"],"Other",2)
        b=one("SELECT * FROM bookings WHERE id=?",(key,))
        self.assertEqual((b["user_id"],b["created_by_user_id"],b["programme_id_at_booking"]),(2,1,1))
        for actor,action in [(3,"cancel"),(2,"delete"),(1,"complete")]:
            with self.assertRaises(RuleError):
                op.change(actor,key,1,action)
        op.change(1,key,1,"delete")
        self.assertIsNone(one("SELECT 1 FROM bookings WHERE id=?",(key,)))
        self.assertTrue(one("SELECT 1 FROM audit_events WHERE target_id=? AND action='DELETE'",(key,)))
        key=op.book(2,self.slot()["id"],"Other")
        self.clock=datetime(2026,12,2,11,tzinfo=LONDON)
        op.change(1,key,1,"complete")
        self.assertEqual(one("SELECT status_code FROM bookings WHERE id=?",(key,))[0],"COMPLETED")

    def test_audit_failure_rolls_back(self):
        db().execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit_events BEGIN
                      SELECT RAISE(ABORT,'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            op.book(2,self.slot()["id"],"Other")
        self.assertEqual(self.slot()["used"],0)

    def test_report_fixture_and_privacy(self):
        result=report(1,"2026-11-30","2026-11-30")
        t=result["totals"]
        self.assertEqual((t["places"],t["valid"],t["utilisation"],t["cancellation_rate"],t["teaching"],t["full"]),(24,15,62.5,6.25,1,1))
        self.assertEqual(result["peak_templates"],["S2"])
        self.assertTrue(result["suppressed"])
        self.assertFalse(result["programmes"])
        empty=report(1,"2026-10-01","2026-10-21")
        self.assertEqual(next(iter(empty["weeks"])), "2026-11-30")
        self.assertIsNone(empty["totals"]["utilisation"])
        with self.assertRaises(RuleError):
            report(2,self.day,self.day)

    def test_http_member_workflow_and_scope(self):
        self.assertEqual(self.client.get("/resources").status_code,302)
        csrf=self.login(2)
        self.assertEqual(self.client.get("/admin/reports").status_code,403)
        self.assertEqual(self.client.post("/bookings",data={"slot_id":self.slot()["id"]}).status_code,400)
        self.assertEqual(self.client.post("/bookings",data={"slot_id":self.slot()["id"],"reason":"Other","owner":3,"csrf":csrf}).status_code,403)
        result=self.client.post("/bookings",data={"csrf":csrf,"slot_id":self.slot()["id"],"reason":"Academic help"},follow_redirects=True)
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.request.path,"/bookings")
        self.assertIn(b"Reschedule",result.data)
        self.assertIn(b"confirmed",result.data)
        key=one("SELECT max(id) FROM bookings")[0]
        move=self.client.get(f"/resources/5/slots?date={self.day}&move={key}&version=1")
        self.assertIn(b"Move to S2",move.data)
        response=self.client.post(f"/bookings/{key}/reschedule",data={"csrf":csrf,"version":1,"target":self.slot(5,2)["id"]},follow_redirects=True)
        self.assertEqual(response.status_code,200)
        self.assertIn(b"Booking rescheduled",response.data)
        self.assertEqual(self.client.get(f"/resources?q=unmatched&date={self.day}").status_code,200)
        foreign=op.book(3,self.slot()["id"],"Other")
        self.assertEqual(self.client.get(f"/resources?move={foreign}&version=1").status_code,403)
        self.assertNotIn(b"Robin Shah",self.client.get("/bookings").data)

    def test_http_admin_pages_and_validation(self):
        token=self.login(1)
        for url in ["/resources","/resources/1/slots","/bookings","/admin/bookings","/admin/resources","/admin/courses","/admin/schedule","/admin/reports"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.get("/admin/reports?start=invalid").status_code,400)
        self.assertEqual(self.client.get("/admin/resources?edit=900000").status_code,404)
        self.assertEqual(self.client.get("/admin/schedule",environ_overrides={"REMOTE_ADDR":"192.0.2.1"}).status_code,403)
        data=dict(csrf=token,resource_code="TEST-SCOPE",name="Room",type_id="1",department_id="1",location="A")
        res=self.client.post("/admin/resources",data=data,follow_redirects=True)
        self.assertIn(b"TEST-SCOPE",res.data)
        self.assertEqual(self.client.post("/admin/resources",data=data).status_code,409)

    def test_unpublished_and_lunch(self):
        self.login(2)
        page=self.client.get("/resources/2/slots?date=2027-05-01")
        self.assertEqual(page.data.count(b">Closed</span>"),6)
        self.assertNotIn(b"Book S1",page.data)
        self.assertNotIn(b">13:00",page.data)

    def test_restarting_keeps_user_changes(self):
        key=op.book(2,self.slot()["id"],"Other")
        again=create_app(self.app.config)
        with again.app_context():
            self.assertEqual(one("SELECT status_code FROM bookings WHERE id=?",(key,))[0],"BOOKED")
            self.assertEqual(one("SELECT count(*) FROM resource_types")[0],5)
