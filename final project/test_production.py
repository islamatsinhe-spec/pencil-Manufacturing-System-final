"""Headless unit tests for the production logic (no Tk window or InfluxDB needed)."""
import time
import unittest
from queue import Queue
from unittest.mock import patch

import app
from app import ProductionLine


def wait_until(condition, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


class ProductionLineTests(unittest.TestCase):
    def setUp(self):
        self.line = ProductionLine(Queue())

    def tearDown(self):
        self.line.close()

    def test_fault_blocks_restart_until_reset(self):
        self.line.trigger_machine_fault('Graphite Insertion', 'Test fault')
        self.assertTrue(self.line.faulted)
        self.line.start()
        self.assertFalse(self.line.running)
        self.line.reset()
        self.assertFalse(self.line.faulted)
        self.assertEqual((self.line.total, self.line.good, self.line.defective), (0, 0, 0))

    def test_reset_clears_counters_and_fault(self):
        self.line.total, self.line.good, self.line.defective = 5, 4, 1
        self.line.trigger_machine_fault()
        self.line.reset()
        self.assertEqual((self.line.total, self.line.good, self.line.defective), (0, 0, 0))
        self.assertFalse(self.line.faulted)

    def test_product_defect_rejects_item_but_line_keeps_running(self):
        with patch.object(app, 'CYCLE_SECONDS', 0.02), patch.object(app, 'STATION_DELAY', 0.0), \
             patch.object(app, 'PRODUCT_DEFECT_PROBABILITY', 1.0), patch.object(app, 'MACHINE_FAULT_PROBABILITY', 0.0):
            self.line.start()
            self.assertTrue(wait_until(lambda: self.line.defective >= 2))
            self.assertTrue(self.line.running)
            self.assertFalse(self.line.faulted)
            self.line.stop()
        self.assertEqual(self.line.good, 0)
        self.assertEqual(self.line.total, self.line.defective)

    def test_machine_fault_stops_line_and_blocks_start(self):
        with patch.object(app, 'CYCLE_SECONDS', 0.02), patch.object(app, 'STATION_DELAY', 0.0), \
             patch.object(app, 'MACHINE_FAULT_PROBABILITY', 1.0):
            self.line.start()
            self.assertTrue(wait_until(lambda: self.line.faulted))
        self.assertFalse(self.line.running)
        self.line.start()
        self.assertFalse(self.line.running)

    def test_counters_add_up_and_product_ids_stay_unique_after_reset(self):
        with patch.object(app, 'CYCLE_SECONDS', 0.02), patch.object(app, 'STATION_DELAY', 0.0), \
             patch.object(app, 'PRODUCT_DEFECT_PROBABILITY', 0.5), patch.object(app, 'MACHINE_FAULT_PROBABILITY', 0.0):
            self.line.start()
            self.assertTrue(wait_until(lambda: self.line.total >= 3))
            self.line.stop()
            self.assertEqual(self.line.total, self.line.good + self.line.defective)
            seq_before_reset = self.line.product_seq
            self.line.reset()
            self.assertEqual(self.line.total, 0)
            self.assertEqual(self.line.product_seq, seq_before_reset)


if __name__ == '__main__':
    unittest.main(verbosity=2)
