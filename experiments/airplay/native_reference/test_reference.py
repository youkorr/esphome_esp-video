import io
import unittest
from reference import State,jpeg_frames

class Tests(unittest.TestCase):
    def test_pin_lifecycle(self):
        now=[0]
        state=State("Reference",clock=lambda:now[0])
        row=" "*10+"8"*52
        for _ in range(8):
            state.line(row+"\n")
        self.assertTrue(state.snapshot()["pin"])
        state.line("registered new client: ignored")
        self.assertFalse(state.snapshot()["pin"])
        for _ in range(8):
            state.line(row)
        now[0]=121
        self.assertFalse(state.snapshot()["pin"])
        self.assertFalse(state.snapshot()["registered"])
        state.line('register_dnssd: advertised AirPlay service with "Features" code = 0x123')
        self.assertTrue(state.snapshot()["registered"])
        state.line("raop_rtp_mirror starting mirroring")
        self.assertTrue(state.snapshot()["active"])
        state.line("Open connections: 0")
        self.assertFalse(state.snapshot()["active"])
    def test_jpeg_parser(self):
        a=b"\xff\xd8one\xff\xd9"
        b=b"\xff\xd8two\xff\xd9"
        self.assertEqual(list(jpeg_frames(io.BytesIO(b"noise"+a+b))),[a,b])
if __name__=="__main__":
    unittest.main()
