import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from booking import create_app
from booking.db import LONDON, db, one, rows
from booking import operations as op
from booking.rules import RuleError


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = datetime(2026, 12, 1, 8, tzinfo=LONDON)
        self.app = create_app({"DATABASE": self.tmp.name+"/test.db", "SECRET_KEY": "test",
                               "CLOCK": lambda: self.clock, "TESTING": True})
        ctx = self.app.app_context()
        ctx.push()
        self.addCleanup(ctx.pop)
        self.admin, self.student, self.staff = 1, 2, 3
        self.day = (self.clock.date()+timedelta(days=20)).isoformat()
        op.publish(1, [1], self.day, self.day, [1,2,3,4,5,6])
        self.a, self.b = [r["id"] for r in rows("SELECT id FROM resource_slots WHERE resource_id=1 AND slot_date=? ORDER BY time_slot_id",(self.day,))][:2]

    def test_templates_and_publication(self):
        self.assertEqual(0, op.publish(1,[1],self.day,self.day,[1,2,3,4,5,6]))
        self.assertEqual([540,660,840,960,1080,1200],[r[0] for r in rows("SELECT start_min FROM time_slots ORDER BY id")])

    def test_last_place_and_duplicate(self):
        op.edit_slot(1,self.a,1,1,None)
        barrier = threading.Barrier(2)
        def attempt(uid):
            with self.app.app_context():
                barrier.wait()
                try:
                    op.book(uid,self.a,"Coursework")
                    return True
                except RuleError:
                    return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt,[2,3])),[False,True])
        self.assertEqual(one("SELECT used FROM slot_details WHERE id=?",(self.a,))[0],1)
        op.book(2,self.b,"Coursework")
        with self.assertRaisesRegex(RuleError,"already"):
            op.book(2,self.b,"Coursework")

    def test_move_rolls_back_and_version(self):
        source = op.book(2,self.a,"Coursework")
        op.edit_slot(1,self.b,1,1,None)
        op.book(3,self.b,"Coursework")
        with self.assertRaisesRegex(RuleError,"Full"):
            op.change(2,source,1,"reschedule",self.b)
        self.assertEqual(one("SELECT resource_slot_id FROM bookings WHERE id=?",(source,))[0],self.a)
        op.change(2,source,1,"cancel")
        with self.assertRaises(RuleError):
            op.change(2,source,1,"cancel")
        self.assertEqual(one("SELECT used FROM slot_details WHERE id=?",(self.a,))[0],0)
