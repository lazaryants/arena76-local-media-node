import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import destination_admin as admin


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.patch=patch.object(admin,"ROOT",self.root)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.config={"name":"Test","camera":1,"url":"rtmp://example.org/live/private-key"}
        self.info={"ActiveState":"inactive","MainPID":"0","UnitFileState":"disabled","Job":"0"}

    def test_slot_validation(self):
        for i in (True,0,17,"1","../1"):
            with self.assertRaises(admin.Rejected):
                admin.unit(i)

    def test_create_edit_delete(self):
        with patch.object(admin,"states",side_effect=lambda ids:{admin.unit(i):self.info for i in ids}), patch.object(admin,"checked_file"), patch.object(admin,"rates",return_value={}):
            slot=admin.dispatch({"op":"create","config":self.config})["slot"]
            self.assertEqual(slot,1)
            self.assertNotIn("private-key",str(admin.dispatch({"op":"list"})))
            admin.dispatch({"op":"edit","slot":slot,"config":{"name":"New","camera":2,"url":""}})
            self.assertEqual(admin.read_config(self.root/"1.json")["url"],self.config["url"])
            admin.dispatch({"op":"delete","slot":slot})
            self.assertFalse((self.root/"1.json").exists())

    def test_running_edit_and_enabled_delete_rejected(self):
        admin.save(1,self.config)
        with patch.object(admin,"checked_file"), patch.object(admin,"states",return_value={admin.unit(1):{**self.info,"ActiveState":"active"}}):
            with self.assertRaises(admin.Rejected):
                admin.dispatch({"op":"edit","slot":1,"config":self.config})
        with patch.object(admin,"checked_file"), patch.object(admin,"states",return_value={admin.unit(1):{**self.info,"UnitFileState":"enabled"}}):
            with self.assertRaises(admin.Rejected):
                admin.dispatch({"op":"delete","slot":1})

    def test_commands_are_fixed(self):
        admin.save(1,self.config)
        with patch.object(admin,"checked_file"),patch.object(admin,"run") as run:
            admin.dispatch({"op":"action","slot":1,"action":"start"})
            run.assert_called_once_with("--no-block","start","arena-destination@1.service")
            run.reset_mock()
            for payload in ({"op":"action","slot":1,"action":"restart"},
                            {"op":"action","slot":"mediamtx.service","action":"stop"},
                            {"op":"action","slot":1,"action":"stop","unit":"mediamtx.service"}):
                with self.assertRaises(admin.Rejected):
                    admin.dispatch(payload)
            run.assert_not_called()
