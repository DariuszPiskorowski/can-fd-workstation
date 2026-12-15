import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.setdefault("CAN_AI_DATA", tempfile.mkdtemp())
os.environ.setdefault("CAN_AI_WORKSPACE", tempfile.mkdtemp())
from decode import clean_rule, decode, matches  # noqa: E402
from store import Store  # noqa: E402


def rule(**extra):
    return clean_rule({"name": "v", "canId": "7E8", "startByte": 3, "length": 2, "endian": "little", **extra})


class DecodeTest(unittest.TestCase):
    data = "62 F1 90 D2 04".split()

    def test_endianness(self):
        self.assertEqual(decode(rule(), self.data)[1], 1234)
        self.assertEqual(decode(rule(endian="motorola"), self.data)[1], 0xD204)

    def test_signed_scale_limits(self):
        self.assertEqual(decode(rule(signed=True, endian="big"), self.data)[0], 0xD204 - 0x10000)
        self.assertEqual(decode(rule(scale="0,1", lower=100, upper=123.4), self.data)[1:], (123.4, "OK"))
        self.assertEqual(decode(rule(upper=1000), self.data)[2], "NOK")
        self.assertIsNone(decode(rule(), self.data)[2])

    def test_bits_short_frame_and_match(self):
        self.assertEqual(decode(rule(length=1, bitStart=4, bitLength=4), self.data)[1], 0xD)
        self.assertIsNone(decode(rule(), self.data[:4]))
        frame = {"canId": "7E8", "interface": "can0", "data": self.data}
        self.assertTrue(matches(rule(match="62 F1 90"), frame))
        self.assertFalse(matches(rule(match="62F191"), frame))
        self.assertFalse(matches(rule(interface="can1"), frame))

    def test_rejects_bad_rules(self):
        for bad in ({"length": 9}, {"canId": "xyz"}, {"lower": 2, "upper": 1}, {"bitLength": 17}):
            with self.assertRaises(ValueError):
                rule(**bad)


class TrackTest(unittest.TestCase):
    def test_one_row_per_id_with_changed_bytes(self):
        from core import track
        table = {}
        for t, data in ((1000, ["02", "00"]), (1100, ["02", "01"]), (1200, ["02", "01"])):
            track(table, {"dir": "RX", "interface": "can1", "canId": "1BFE5201", "data": data, "time": t})
        row, = table.values()
        self.assertEqual((row["count"], row["period"], row["changed"]), (3, 100, {1: 1100}))


class AutoSendTest(unittest.TestCase):
    def test_ai_sends_by_itself_only_to_the_module(self):
        import core as app
        good = {"interface": "can1", "canId": "1bfe5200"}
        self.assertTrue(app.may_auto_send(good))
        for other in ({"canId": "7E0"}, {"interface": "can0"}, {"canId": "zz"}):
            self.assertFalse(app.may_auto_send({**good, **other}))
        app.state.module["auto"] = False
        self.addCleanup(app.state.module.update, auto=True)
        self.assertFalse(app.may_auto_send(good))


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "ws", Path(temp.name) / "trash")

    def test_folders_only_on_request(self):
        self.store.save("", "PV.txt", b"root-text")
        self.store.mkdir("Alpha")
        self.assertEqual(self.store.save("Alpha", "cfg.PCF", b"secret-alpha"), "cfg.txt")
        self.assertNotIn("secret-alpha", self.store.context([])[0])
        self.assertIn("root-text", self.store.context([])[0])
        self.assertIn("secret-alpha", self.store.context(["Alpha"])[0])
        self.assertEqual(self.store.mentioned("uruchom test dla alpha."), ["Alpha"])
        self.assertEqual(self.store.mentioned("alphabet"), [])

    def test_excel_is_read(self):
        from openpyxl import Workbook
        book, buffer = Workbook(), io.BytesIO()
        book.active.append(["Voltage", 11.5, 12.5])
        book.save(buffer)
        self.store.save("", "Matrix.xlsx", buffer.getvalue())
        self.assertIn("B1=11.5 | C1=12.5", self.store.context([])[0])

    def test_paths_stay_inside(self):
        for folder, name in (("..", "a.txt"), ("", "../a.txt"), ("", "/etc/passwd"), ("", ".hidden.txt")):
            with self.assertRaises(ValueError):
                self.store.save(folder, name, b"x")
        with self.assertRaises(ValueError):
            self.store.delete("")


if __name__ == "__main__":
    unittest.main()
