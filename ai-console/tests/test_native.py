import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.setdefault("CAN_AI_DATA", tempfile.mkdtemp())
os.environ.setdefault("CAN_AI_WORKSPACE", tempfile.mkdtemp())

from PyQt5 import QtWidgets  # noqa: E402

import core  # noqa: E402
import native  # noqa: E402
from decode import clean_rule  # noqa: E402

APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
APP.setStyle("Fusion")
APP.setPalette(native.dark_palette())
APP.setStyleSheet(native.STYLE)


def rx(can_id, data, t=None, bus="can1"):
    core.state.add({"dir": "RX", "time": t or int(time.time() * 1000), "interface": bus, "canId": can_id,
                    "data": data.split(), "isFd": True, "isExtendedId": True})


class NativeTest(unittest.TestCase):
    def setUp(self):
        core.reset()
        core.state.set_rules([], drop=list(core.state.rules))
        core.state.module.update(tx="1BFE5200", rx="1BFE5201", bus="can1", auto=True)
        core.state.projects = []
        self.window = native.MainWindow()
        self.addCleanup(self.window.close)

    def test_one_row_per_id_module_first_changed_bytes_coloured(self):
        t = int(time.time() * 1000)
        for n in range(3):
            rx("12DD54DA", "30 0A 00", t + n)
            rx("1BFE5201", f"02 EA {n:02X} 55", t + n)
        core.state.add({"dir": "TX", "time": t, "interface": "can1", "canId": "1BFE5200",
                        "data": ["02", "AA"], "isFd": True, "isExtendedId": True})
        self.window.tick()
        table = self.window.terminal.table
        self.assertEqual(table.rowCount(), 3)  # TX module, RX module, one other ID
        self.assertEqual([table.item(r, 2).text() for r in range(3)], ["1BFE5200", "1BFE5201", "12DD54DA"])
        self.assertEqual(table.item(1, 5).text(), "3")
        mine, other = table.item(1, 4).data(native.HTML_ROLE), table.item(2, 4).data(native.HTML_ROLE)
        self.assertEqual(mine.count(native.AMBER), 1)  # only byte 2 (the counter) changed
        self.assertNotIn(native.AMBER, other)
        self.assertEqual(table.item(2, 0).foreground().color().name(), native.OTHER)
        self.assertEqual(table.item(1, 0).foreground().color().name(), native.OK)

    def test_rule_result_and_verdict_in_right_column(self):
        core.state.set_rules([clean_rule({"name": "Napięcie", "canId": "1BFE5201", "startByte": 2, "length": 2,
                                          "endian": "little", "scale": 0.01, "unit": "V",
                                          "lower": 11.5, "upper": 12.5})])
        rx("1BFE5201", "02 EA D2 04")
        self.window.tick()
        card = self.window.results.cards["Napięcie"]
        self.assertEqual(card.value.text(), "12.34 V")
        self.assertEqual(card.tag.text(), "OK")
        self.assertTrue(self.window.results.verdict.text().startswith("OK"))
        rx("1BFE5201", "02 EA FF FF")
        self.window.tick()
        self.assertEqual(self.window.results.cards["Napięcie"].tag.text(), "NOK")
        self.assertTrue(self.window.results.verdict.text().startswith("NEGATYWNY"))

    def test_new_rule_uses_the_latest_frame_already_received(self):
        rx("1BFE5201", "02 EA D2 04")
        core.state.set_rules([clean_rule({"name": "late", "canId": "1BFE5201", "startByte": 2, "length": 2,
                                          "endian": "little", "scale": 0.01})])
        self.assertEqual(core.state.results["late"]["value"], 12.34)

    def test_send_bar_goes_through_core(self):
        sent = []
        core.bridge = types.SimpleNamespace(connected=True, emit=lambda *a: sent.append(a))
        terminal = self.window.terminal
        terminal.send_id.setText("7E0")
        terminal.send_data.setText("22 F1 90")
        terminal.ext.setChecked(False)
        terminal.fd.setChecked(False)
        terminal.send()
        event, payload = sent[0]
        self.assertEqual((event, payload["canId"], payload["data"], payload["isFd"]), ("send_frame", "7E0",
                         ["22", "F1", "90"], False))
        self.assertEqual(core.state.table["TX|can1|7E0"]["count"], 1)

    def test_projects_follow_checkbox(self):
        core.store.mkdir("Alpha")
        self.addCleanup(core.store.delete, "Alpha")
        self.window.files.refresh()
        item = self.window.files.tree.topLevelItem(1).child(0)
        item.setCheckState(0, native.Qt.Checked)
        self.assertEqual(core.state.projects, ["Alpha"])
        self.window.tick()
        self.assertEqual(self.window.chat.chips.count(), 2)  # the chip and the stretch

    def test_chat_renders_exchange_and_markdown_table_safely(self):
        self.window.chat.add({"role": "ai", "text": "| a | b |\n|---|---|\n| 1 | 2 |\n\n<img src='http://x.invalid/a.png'>",
                              "exchanges": [{"interface": "can1", "canId": "1BFE5200", "data": "02 AA",
                                             "label": "start", "rxId": "1BFE5201", "rx": ["02 EA"]}],
                              "frames": [{"interface": "can1", "canId": "7E0", "data": "22 F1 90", "label": "x"}],
                              "files": []})
        page = self.window.chat.view.toHtml().lower()
        self.assertIn("<table", page)
        self.assertNotIn("x.invalid", page)
        self.assertIn("send:0", page)


if __name__ == "__main__":
    unittest.main()
