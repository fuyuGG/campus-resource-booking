import re
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from booking import create_app
from booking import operations as op
from booking.charts import report_charts
from booking.db import LONDON, one, rows
from booking.reports import report
from booking.rules import RuleError


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = datetime(2026, 12, 1, 9, tzinfo=LONDON)
        self.config = dict(DATABASE=folder.name + "/test.db", SECRET_KEY="qa", TESTING=True, CLOCK=lambda:self.clock)
        self.app = create_app(self.config)
        ctx = self.app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.client = self.app.test_client()

    def login(self, uid=1):
        def token(response):
            return re.search(rb'name="csrf" value="([^"]+)"', response.data)[1].decode()
        csrf = token(self.client.get("/"))
        self.client.post("/", data=dict(csrf=csrf, persona=uid))
        return token(self.client.get("/resources"))

    def test_retire_preview_drilldown_and_race(self):
        csrf = self.login()
        preview = self.client.get("/admin/resources?retire=1")
        self.assertIn(b'View unfinished bookings', preview.data)
        self.assertIn(b'resource=1&amp;status=BOOKED', preview.data)
        result = self.client.get("/admin/bookings?resource=1&status=BOOKED")
        self.assertIn(b'Silent Study Room', result.data)
        self.assertIn(b'<option value="1" selected>', result.data)
        self.assertNotIn(b'<h3>R0.39 Computing Lab</h3>', result.data)
        self.assertIn(b'Confirm retirement', self.client.get("/admin/resources?retire=5").data)
        slot = one("SELECT id FROM resource_slots WHERE resource_id=5 AND slot_date='2026-12-02' LIMIT 1")[0]
        op.book(2,slot,"Coursework")
        after = self.client.post("/admin/resources", data=dict(csrf=csrf,id=5,action="retire"),follow_redirects=True)
        self.assertIn(b'View unfinished bookings',after.data)
        self.assertEqual(one("SELECT is_active FROM resources WHERE id=5")[0],1)
        self.clock += timedelta(days=5)
        self.assertEqual(op.unfinished_count(5),0)
        self.client.get("/bookings")
        before = report(1,"2026-12-02","2026-12-02",resource="5")
        op.retire_resource(1,5)
        self.assertEqual(one("SELECT status_code FROM bookings WHERE resource_slot_id=?",(slot,))[0],"COMPLETED")
        self.assertEqual(report(1,"2026-12-02","2026-12-02",resource="5")["totals"],before["totals"])

    def test_course_editor_and_confirmed_removal(self):
        csrf = self.login()
        slot = one("""SELECT id FROM resource_slots WHERE resource_id=2 AND slot_date='2026-12-02' AND course_id=1""")[0]
        op.edit_slot(1,slot,11,0,1)
        url = f"/admin/courses/1/allocations/{slot}/remove"
        self.assertIn(b'Historical', self.client.get("/admin/courses?edit=1").data)
        self.assertEqual(self.client.post(url,data=dict(csrf=csrf)).status_code,400)
        response = self.client.post(url,data=dict(csrf=csrf,confirm="remove"),follow_redirects=True)
        self.assertIn(b"Teaching allocation removed",response.data)
        self.assertEqual(tuple(one("SELECT course_id,capacity,is_open FROM resource_slots WHERE id=?",(slot,))), (None,11,0))
        self.assertEqual(self.client.post(url,data=dict(csrf=csrf,confirm="remove")).status_code,409)
        past = one("SELECT id FROM resource_slots WHERE course_id=1 AND slot_date='2026-11-30'")[0]
        with self.assertRaises(RuleError):
            op.remove_allocation(1,1,past)
        with self.assertRaises(RuleError):
            op.remove_allocation(2,1,slot)

    def test_weekly_chart_uses_future_start_and_status(self):
        # Use a separate resource type/department combination with a known cohort.
        r = op.save_resource(1,dict(resource_code="TEST-WEEK",name="Test",type_id=3,department_id=3,location="Test"))
        op.publish(1,[r],"2026-12-01","2026-12-08",[2,3])
        slots = rows("SELECT id FROM resource_slots WHERE resource_id=? ORDER BY slot_date,time_slot_id",(r,))
        op.book(2,slots[0][0],"Other")
        cancelled = op.book(3,slots[1][0],"Other")
        op.change(3,cancelled,1,"cancel")
        op.book(2,slots[-1][0],"Other")
        def current():
            return report(1,"2026-12-01","2026-12-20","3","3",upcoming=True)["weeks"]
        self.assertEqual(current(),{"2026-11-30":[1,1],"2026-12-07":[1,0],"2026-12-14":[0,0]})
        self.clock = self.clock.replace(hour=11)
        self.assertEqual(current()["2026-11-30"],[0,1])
        self.clock = self.clock.replace(hour=14)
        self.assertEqual(current()["2026-11-30"],[0,0])

    def test_chart_types_data_and_privacy(self):
        d = report(1,"2026-11-04","2026-12-01")
        specs = {c["title"]: c for c in report_charts(d)}
        self.assertEqual(specs["Resource demand"]["kind"],"bar")
        for title in ("Demand by time slot","Demand by date","Cancellations by date"):
            self.assertEqual(specs[title]["kind"],"line")
        self.assertEqual(specs["Student programmes"]["kind"],"pie")
        self.assertGreaterEqual(len(specs["Student programmes"]["labels"]),3)
        self.assertEqual(sum(specs["Student programmes"]["series"][0]["values"]),sum(g["bookings"] for g in d["programmes"]))
        private = report(1,"2026-11-30","2026-11-30")
        hidden = next(c for c in report_charts(private) if c["kind"]=="pie")
        self.assertFalse(hidden["labels"])
        self.assertFalse(hidden["series"][0]["values"])

    def test_scoped_upcoming_dashboard_and_filter_memory(self):
        self.login()
        report_url = "/admin/reports/upcoming?resource=5&start=2026-12-02&end=2026-12-02"
        slot = one("SELECT id FROM resource_slots WHERE resource_id=5 AND slot_date='2026-12-02' LIMIT 1")[0]
        key = op.book(2,slot,"Academic help")
        data = report(1,"2026-12-02","2026-12-02",resource="5",upcoming=True)
        self.assertEqual((data["totals"]["valid"], data["totals"]["places"]), (1,24))
        self.assertTrue(data["suppressed"])
        self.assertIn(b"Current booking rate",self.client.get(report_url).data)
        self.assertIn(b"Not applicable for one resource",self.client.get(report_url).data)
        history = self.client.get("/admin/reports?resource=2")
        self.assertNotIn(b"Weekly trend",history.data)
        restored = self.client.get("/admin/reports/upcoming",follow_redirects=True)
        self.assertEqual(restored.request.args["resource"],"5")
        self.assertEqual(restored.request.args["end"],"2026-12-02")
        token = self.client.get("/bookings")
        csrf = re.search(rb'name="csrf" value="([^"]+)"',token.data)[1].decode()
        url = f"/bookings/{key}/cancel"
        self.assertEqual(self.client.post(url,data=dict(csrf=csrf,version=1)).status_code,400)
        self.client.post(url,data=dict(csrf=csrf,version=1,confirm="cancel"))
        after = report(1,"2026-12-02","2026-12-02",resource="5",upcoming=True)
        self.assertEqual((after["totals"]["valid"],after["totals"]["cancelled"]),(0,1))

    def test_restore_on_full_slot_then_after_a_place_opens(self):
        csrf = self.login()
        slot = one("""SELECT id FROM resource_slots WHERE resource_id=5
                   AND slot_date='2026-12-02' AND time_slot_id=2""")[0]
        op.edit_slot(1,slot,1,1,None)
        key = op.book(2,slot,"Coursework")
        op.change(2,key,1,"cancel")
        before = dict(one("SELECT * FROM bookings WHERE id=?", (key,)))
        other = op.book(3,slot,"Other")
        url = f"/bookings/{key}/restore?resource=5&status=CANCELLED"
        response = self.client.post(url,data=dict(csrf=csrf,version=2,confirm="restore"),follow_redirects=True)
        self.assertEqual(response.request.args["status"],"CANCELLED")
        self.assertIn(b'role="alert"', response.data)
        self.assertIn(b"The original slot is full",response.data)
        self.assertEqual(dict(one("SELECT * FROM bookings WHERE id=?", (key,))),before)
        op.change(3,other,1,"cancel")
        with self.assertRaises(RuleError) as denied:
            op.change(2,key,2,"restore")
        self.assertEqual(denied.exception.status,403)
        unconfirmed = self.client.post(url,data=dict(csrf=csrf,version=2))
        self.assertEqual(unconfirmed.status_code,400)
        self.assertEqual(dict(one("SELECT * FROM bookings WHERE id=?", (key,))),before)
        result = self.client.post(url,data=dict(csrf=csrf,version=2,confirm="restore"),follow_redirects=True)
        self.assertIn(b"restored to its original slot",result.data)
        b = one("SELECT * FROM bookings WHERE id=?", (key,))
        self.assertEqual((b["status_code"],b["version"],b["cancelled_at_utc"]),("BOOKED",3,None))
        for field in ("id","user_id","resource_slot_id","created_at_utc","created_by_user_id","reason_code","programme_id_at_booking"):
            self.assertEqual(b[field],before[field])
        self.assertEqual(one("SELECT used FROM slot_details WHERE id=?",(slot,))[0],1)
        with self.assertRaises(RuleError):
            op.change(1,key,2,"restore")
        self.assertEqual(one("""SELECT count(*) FROM audit_events WHERE action='RESTORE'
                              AND target_type='booking' AND target_id=? AND actor_user_id=1""",(key,))[0],1)

    def test_restore_rechecks_teaching_and_start_time(self):
        slot = one("""SELECT id FROM resource_slots WHERE resource_id=5
                   AND slot_date='2026-12-02' AND time_slot_id=1""")[0]
        key = op.book(2,slot,"Other")
        op.change(2,key,1,"cancel")
        op.edit_slot(1,slot,4,1,1)
        with self.assertRaisesRegex(RuleError,"Teaching allocated"):
            op.change(1,key,2,"restore")
        op.edit_slot(1,slot,4,1,None)
        self.clock += timedelta(days=1)
        with self.assertRaisesRegex(RuleError,"In progress"):
            op.change(1,key,2,"restore")

    def test_existing_install_upgrade_keeps_user_edits_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = {**self.config,"DATABASE":folder+"/legacy.db"}
            with patch("booking.seed.expand_demo"):
                legacy = create_app(cfg)
            with legacy.app_context():
                resource = dict(one("SELECT * FROM resources WHERE id=1"))
                resource["name"] = "Administrator's own name"
                op.save_resource(1,resource,1)
                before = [tuple(b) for b in rows("SELECT * FROM bookings ORDER BY id")]
            upgraded = create_app(cfg)
            with upgraded.app_context():
                self.assertEqual(one("SELECT name FROM resources WHERE id=1")[0],resource["name"])
                self.assertEqual(one("SELECT name FROM resources WHERE id=2")[0],"R0.39 Computing Lab")
                self.assertEqual([tuple(b) for b in rows("SELECT * FROM bookings WHERE id<=? ORDER BY id",(before[-1][0],))],before)
                count = one("SELECT count(*) FROM bookings")[0]
                self.assertGreater(count,500)
            with create_app(cfg).app_context():
                self.assertEqual(one("SELECT count(*) FROM bookings")[0],count)
                self.assertEqual(one("SELECT count(*) FROM demo_releases")[0],1)
