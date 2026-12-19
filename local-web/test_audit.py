import json
import unittest
from unittest.mock import patch
from audit_events import AUTH_UNIT,CONTROL_UNIT,PREFIX,parse_journal,control_event

class AuditTests(unittest.TestCase):
    def test_structured_events_only_and_redaction(self):
        event={"actor":"chief","scope":"admin","action":"profile_add","status":"accepted","slots":[1],
               "audio_mode":"auto","url":"rtmp://secret/live/key","password":"secret"}
        def row(unit,msg):
            return json.dumps({"_SYSTEMD_UNIT":unit,"MESSAGE":msg,"__REALTIME_TIMESTAMP":"1797566400000000"})
        data="\n".join([row(CONTROL_UNIT,PREFIX+json.dumps(event)),
                        row("other.service",PREFIX+json.dumps(event)),
                        row(CONTROL_UNIT,"error rtmp://secret/live/key"),
                        row(CONTROL_UNIT,PREFIX+json.dumps({**event,"actor":"rtmp://secret"})),
                        row(AUTH_UNIT,PREFIX+json.dumps(event))])
        events=parse_journal(data)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["actor"],"chief")
        self.assertEqual(events[0]["audio_mode"],"auto")
        self.assertNotIn("secret",str(events))

    def test_control_accepted_unknown_and_reads_not_logged(self):
        with patch("audit_events.emit") as emit:
            control_event({"op":"profile_read","slot":1},"admin","chief",{"ok":True})
            emit.assert_not_called()
            control_event({"op":"encoding_save","slots":[1,2],"bitrate":3500},"admin","chief",{"ok":True})
            emit.assert_called_once_with(CONTROL_UNIT,"encoding_save","admin","chief","accepted",slots=[1,2],bitrate=3500)
            emit.reset_mock()
            control_event({"op":"start","slots":[1]},"volleyball","sport",{"ok":False,"error":"Control unavailable; check status before retrying"})
            emit.assert_called_once_with(CONTROL_UNIT,"start","volleyball","sport","unknown",slots=[1])
