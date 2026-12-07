import io
import unittest
from reference import State,jpeg_frames,diagnostic_kind

class Tests(unittest.TestCase):
    def test_pin_lifecycle(self):
        now=[0]
        state=State("Reference",clock=lambda:now[0])
        import contextlib
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            state.line('*** CLIENT MUST NOW ENTER PIN = "0042" AS AIRPLAY PASSWORD\n')
        self.assertNotIn("0042",output.getvalue())
        self.assertEqual(state.snapshot()["pin"],"0042")
        state.line("Open connections: 0")
        self.assertEqual(state.snapshot()["pin"],"0042")
        state.line('*** CLIENT MUST NOW ENTER PIN = "99" AS AIRPLAY PASSWORD')
        self.assertEqual(state.snapshot()["pin"],"0042")
        state.line("registered new client: ignored")
        self.assertFalse(state.snapshot()["pin"])
        state.line('*** CLIENT MUST NOW ENTER PIN = "0917" AS AIRPLAY PASSWORD')
        self.assertEqual(state.snapshot()["pin"],"0917")
        now[0]=121
        self.assertFalse(state.snapshot()["pin"])
        self.assertFalse(state.snapshot()["registered"])
        state.line('register_dnssd: advertised AirPlay service with "Features" code = 0x123')
        self.assertTrue(state.snapshot()["registered"])
        state.line("raop_rtp_mirror starting mirroring")
        self.assertTrue(state.snapshot()["active"])
        state.line("Open connections: 0")
        self.assertFalse(state.snapshot()["active"])
    def test_diagnostics(self):
        self.assertEqual(diagnostic_kind("Error: Resource temporarily unavailable"),"resource unavailable")
        self.assertEqual(diagnostic_kind("Cannot open display :33"),"cannot open X display")
        self.assertIsNone(diagnostic_kind('*** CLIENT MUST NOW ENTER PIN = "0042" AS AIRPLAY PASSWORD'))
    def test_protocol_stage_privacy(self):
        import contextlib
        state=State("Reference")
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            state.line("Handling request GET with URL /info?private-client-id=secret")
            state.line("Handling request SETUP with URL rtsp://private-client-id/secret")
        self.assertIn("GET /info",output.getvalue())
        self.assertIn("SETUP other",output.getvalue())
        self.assertNotIn("secret",output.getvalue())
        self.assertNotIn("private-client-id",output.getvalue())
        self.assertEqual(state.last_stage,"SETUP other")
    def test_jpeg_parser(self):
        a=b"\xff\xd8one\xff\xd9"
        b=b"\xff\xd8two\xff\xd9"
        self.assertEqual(list(jpeg_frames(io.BytesIO(b"noise"+a+b))),[a,b])
if __name__=="__main__":
    unittest.main()
