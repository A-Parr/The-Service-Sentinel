import unittest
from monitor import Store, heartbeat_status, percent

class SentinelTests(unittest.TestCase):
    def setUp(self):
        self.s=Store(":memory:")
        self.s.add("123","Test Bot","presence",0)
    def tearDown(self):
        self.s.db.close()
    def observe(self,state,t):
        return self.s.observe("123",state,t,60)
    def test_confirmation_recovery_and_no_flapping(self):
        self.assertIsNone(self.observe("online",0))
        self.assertEqual(self.observe("online",60),("unknown","online"))
        self.assertIsNone(self.observe("offline",120))
        self.assertIsNone(self.observe("online",180))
        self.assertIsNone(self.observe("offline",240))
        self.assertEqual(self.observe("offline",300),("online","offline"))
        self.assertIsNone(self.observe("online",360))
        self.assertEqual(self.observe("online",420),("offline","online"))
    def test_unknown_not_offline(self):
        self.observe("online",0)
        self.observe("online",60)
        self.assertEqual(self.observe("unknown",120),("online","unknown"))
    def test_restart_does_not_count_gap(self):
        self.observe("online",0)
        self.observe("online",60)
        self.observe("online",120)
        self.assertEqual(self.s.get("123")["online_seconds"],60)
        self.s.reset_samples()
        self.observe("online",7200)
        self.assertEqual(self.s.get("123")["online_seconds"],60)
        self.assertEqual(percent(self.s.get("123")),"100.00%")
    def test_maintenance_excluded_and_history_marked(self):
        self.observe("online",0)
        self.observe("online",60)
        self.s.maintenance("123",True)
        self.observe("offline",120)
        self.observe("offline",180)
        self.observe("offline",240)
        self.assertEqual(self.s.get("123")["offline_seconds"],0)
        self.assertEqual(self.s.history("123")[0]["maintenance"],1)
        self.s.maintenance("123",False)
        self.observe("offline",300)
        self.assertEqual(self.s.get("123")["offline_seconds"],0)
    def test_heartbeat_threshold(self):
        self.s.add("555","Heartbeat","heartbeat",0)
        self.assertEqual(heartbeat_status(self.s.get("555"),179,180),"unknown")
        self.assertEqual(heartbeat_status(self.s.get("555"),181,180),"offline")
        self.assertTrue(self.s.heartbeat("555",200))
        self.assertEqual(heartbeat_status(self.s.get("555"),300,180),"online")
        self.assertEqual(heartbeat_status(self.s.get("555"),381,180),"offline")
        self.assertFalse(self.s.heartbeat("123",300))
    def test_history_retained_after_remove(self):
        self.observe("online",0)
        self.observe("online",60)
        self.s.remove("123")
        self.assertIsNone(self.s.get("123"))
        self.assertEqual(len(self.s.history("123")),1)
    def test_settings_store(self):
        self.s.set("alert_channel","456")
        self.assertEqual(self.s.setting("alert_channel"),"456")

if __name__ == "__main__":
    unittest.main()
