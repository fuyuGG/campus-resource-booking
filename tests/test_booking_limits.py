import tempfile
import unittest
from datetime import datetime

from booking import create_app
from booking import operations as op
from booking.db import LONDON, db, one
from booking.rules import RuleError


class BookingLimitsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = dict(DATABASE=folder.name + "/test.db", SECRET_KEY="test", TESTING=True,
                           CLOCK=lambda: datetime(2026, 12, 1, 8, tzinfo=LONDON))
        self.app = create_app(self.config)
        context = self.app.app_context()
        context.push()
        self.addCleanup(context.pop)
        self.day = "2026-12-22"
        self.next_day = "2026-12-23"
        op.publish(1, [1, 2, 3, 4], self.day, self.next_day, [1, 2, 3, 4, 5, 6])
        self.client = self.app.test_client()

    def slot(self, resource, template, date=None):
        return one("""SELECT id FROM resource_slots WHERE resource_id=? AND time_slot_id=? AND slot_date=?""",
                   (resource, template, date or self.day))["id"]

    def login(self, uid):
        with self.client.session_transaction() as session:
            session.clear()
            session.update(uid=uid, csrf="test")

    def test_header_counts_only_todays_bookings_for_the_signed_in_owner(self):
        self.assertNotIn(b'class="daily-bookings"', self.client.get("/").data)
        self.login(2)
        today = "2026-12-01"
        key = op.book(1, self.slot(1, 1, today), "Other", 2)
        op.book(2, self.slot(1, 1), "Other")
        op.book(3, self.slot(1, 2, today), "Other")
        self.assertIn(b"<strong>1/3</strong>", self.client.get("/resources").data)
        response = self.client.post(f"/bookings/{key}/cancel",
                                    data=dict(csrf="test", version=1, confirm="cancel"), follow_redirects=True)
        self.assertIn(b"<strong>0/3</strong>", response.data)

    def test_daily_limit_follows_the_booking_owner_on_every_write(self):
        first = op.book(2, self.slot(1, 1), "Other")
        op.book(1, self.slot(2, 2), "Other", 2)
        op.book(2, self.slot(3, 3), "Other")
        with self.assertRaisesRegex(RuleError, "at most 3"):
            op.book(1, self.slot(4, 4), "Other", 2)

        nearby = op.book(2, self.slot(4, 4, self.next_day), "Other")
        other_owner = op.book(3, self.slot(4, 5), "Other")
        with self.assertRaisesRegex(RuleError, "at most 3"):
            op.change(1, nearby, 1, "reschedule", self.slot(4, 4))
        with self.assertRaisesRegex(RuleError, "at most 3"):
            op.change(1, other_owner, 1, "edit", reason="Other", owner_id=2)
        op.change(2, first, 1, "reschedule", self.slot(1, 6))
        op.change(2, first, 2, "cancel")
        op.change(1, nearby, 1, "reschedule", self.slot(4, 4))
        with self.assertRaisesRegex(RuleError, "at most 3"):
            op.change(1, first, 3, "restore")
        self.assertEqual(one("SELECT status_code FROM bookings WHERE id=?", (first,))[0], "CANCELLED")

    def test_scope_form_filters_directory_and_checks_booking_owner(self):
        self.login(1)
        form = dict(csrf="test", resource_code="TEST-STUDENTS", name="Test Students Only", type_id="2",
                    department_id="3", location="Test lab", booking_scope="1", allowed_departments=["1", "3"])
        created = self.client.post("/admin/resources", data=form, follow_redirects=True)
        self.assertIn(b"TEST-STUDENTS", created.data)
        resource = one("SELECT id FROM resources WHERE resource_code='TEST-STUDENTS'")["id"]
        edit_url = f"/admin/resources?edit={resource}"
        self.assertIn(b'value="3" checked', self.client.get(edit_url).data)
        self.assertIn(b'value="1" checked', self.client.get(edit_url).data)
        op.publish(1, [resource], self.day, self.day, [1, 2])
        slot = self.slot(resource, 1)
        reservation = op.book(1, slot, "Other", 2)
        with self.assertRaisesRegex(RuleError, "restricted to students"):
            op.book(1, slot, "Other", 3)  # Staff in a selected department
        with self.assertRaisesRegex(RuleError, "restricted to students"):
            op.change(1, reservation, 1, "edit", reason="Other", owner_id=3)

        self.login(3)
        self.assertNotIn(b"TEST-STUDENTS", self.client.get("/resources").data)
        page = self.client.get(f"/resources/{resource}/slots?date={self.day}")
        self.assertIn(b"restricted to students", page.data)
        self.assertNotIn(b"Book S1", page.data)
        self.assertEqual(self.client.post("/bookings", data=dict(csrf="test", slot_id=slot, reason="Other")).status_code, 409)

        self.login(1)
        form.update(id=resource, allowed_departments=["3"])
        self.assertEqual(self.client.post("/admin/resources", data=form).status_code, 302)
        self.assertEqual(one("SELECT status_code FROM bookings WHERE id=?", (reservation,))[0], "BOOKED")
        op.change(2, reservation, 1, "cancel")
        with self.assertRaisesRegex(RuleError, "restricted to students"):
            op.change(1, reservation, 2, "restore")
        form["allowed_departments"] = "ALL"
        self.assertEqual(self.client.post("/admin/resources", data=form).status_code, 302)
        op.change(1, reservation, 2, "restore")
        op.book(3, self.slot(resource, 2), "Other")

    def test_admin_profile_search_and_legacy_database_upgrade(self):
        key = op.book(1, self.slot(1, 1), "Other", 2)
        db().execute("DROP INDEX user_campus_id")
        db().execute("ALTER TABLE users DROP COLUMN campus_id")
        db().execute("ALTER TABLE users DROP COLUMN email")
        upgraded = create_app(self.config)
        self.client = upgraded.test_client()
        self.login(1)
        page = self.client.get("/admin/bookings", query_string={"q": f"#{key}"})
        self.assertIn(b"Sam Lee", page.data)
        self.assertIn(b"u1000001", page.data)
        self.assertIn(b"campus-user-2@example.invalid", page.data)
        self.assertIn(b"Applied Artificial Intelligence", page.data)
        for search in ("u1000001", "campus-user-2@example.invalid", "Sam Lee"):
            page = self.client.get("/admin/bookings", query_string={
                "q": search, "date": self.day, "owner_department": "1", "owner_programme": "1"})
            self.assertIn(f"#{key}".encode(), page.data)
        self.login(2)
        member = self.client.get("/bookings", query_string={"q": f"#{key}"})
        self.assertNotIn(b"example.invalid", member.data)
        self.assertNotIn(b"u1000001", member.data)
