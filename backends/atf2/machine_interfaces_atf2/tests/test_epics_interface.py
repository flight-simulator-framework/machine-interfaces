"""ATF2 hardware-interface contracts using in-memory PVs."""
import unittest
from unittest.mock import Mock, call, patch

import numpy as np

from machine_interfaces_atf2.InterfaceATF2_DR import InterfaceATF2_DR
from machine_interfaces_atf2.InterfaceATF2_Ext import CurrentDropToZeroError, InterfaceATF2_Ext
from machine_interfaces_atf2.InterfaceATF2_Linac import InterfaceATF2_Linac
from machine_interfaces_atf2.InterfaceATF2_LinacBT import BT_SEQUENCE, InterfaceATF2_LinacBT

MODULE = "machine_interfaces_atf2.epics_interface"


class HardwareContractTests(unittest.TestCase):
    def test_linac_bt_inventory_through_constructor(self):
        with patch("machine_interfaces_atf2.InterfaceATF2_Linac.PV") as pv:
            pv.return_value.get.return_value = 0.0
            machine = InterfaceATF2_LinacBT()
        self.assertEqual(machine.get_sequence(), BT_SEQUENCE)
        self.assertEqual(len(BT_SEQUENCE), len(set(BT_SEQUENCE)))
        self.assertEqual(len(machine.corrs), 46)
        self.assertIn("ZY21T", machine.get_vcorrectors_names())

    def test_real_ict_values_and_missing_channel_preserve_order(self):
        for cls in (InterfaceATF2_Linac, InterfaceATF2_DR, InterfaceATF2_Ext):
            machine = cls.__new__(cls)
            machine.ict_names = ["a", "b", "c"]
            with patch(MODULE + ".caget_many", return_value=[2.5, None]) as read:
                result = machine.get_icts(["c", "a"])
            self.assertEqual(read.call_args.args[0], ["a", "c"])
            self.assertEqual(result["names"], ["a", "c"])
            np.testing.assert_equal(result["charge"], [2.5, np.nan])

    def test_commands_validate_first_and_report_unconfirmed_writes(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        with patch(MODULE + ".PV") as pv:
            with self.assertRaises(ValueError):
                machine.set_correctors(["a", "b"], [1])
            pv.assert_not_called()
            pv.return_value.get.side_effect = [2.0, None]
            with self.assertRaises(ValueError):
                machine.vary_correctors(["a", "b"], [1, 1])
            pv.return_value.put.assert_not_called()
            pv.return_value.get.side_effect = [3.0, 4.0]
            machine._wait_for_magnet_readback = Mock(return_value=False)
            with self.assertRaisesRegex(RuntimeError, "a: current readback"):
                machine.vary_correctors(["a", "b"], [1, 1])
            pv.return_value.put.assert_called_once_with(4.0)

    def test_legacy_duplicate_setpoints_restore_once(self):
        machine = InterfaceATF2_LinacBT.__new__(InterfaceATF2_LinacBT)
        machine._wait_for_magnet_readback = Mock(return_value=True)
        with patch(MODULE + ".PV") as pv:
            self.assertTrue(machine.set_correctors(["ZX10T", "ZX10T"], [1., 1.]))
            pv.return_value.put.assert_called_once_with(1.)
            pv.reset_mock()
            with self.assertRaises(ValueError):
                machine.set_correctors(["ZX10T", "ZX10T"], [1., 2.])
            pv.assert_not_called()

    def test_linear_knob_returns_to_original_position(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.linear_matrix = {"Ax": {"mag": (2., -3.)}}
        machine._linear_knob_values = {"Ax": 0.}
        machine._manual_position_origin = None
        positions = {"mag:MAG:DES:X": 10., "mag:MAG:DES:Y": 20.}

        def read(name, default=None):
            if name.endswith(":TRIM"):
                return 0
            return positions[name.replace(":MAG:X", ":MAG:DES:X").replace(":MAG:Y", ":MAG:DES:Y")]
        machine._pv_get = read
        machine._write_mover_pv = positions.__setitem__
        with patch("machine_interfaces_atf2.InterfaceATF2_Ext.time.sleep"):
            for value in (1., 2., 0.):
                machine.set_linear_knob("Ax", value)
                self.assertEqual(positions["mag:MAG:DES:X"], 10. + 2. * value)
                self.assertEqual(positions["mag:MAG:DES:Y"], 20. - 3. * value)

    def test_quadrupole_stage_only_and_alias_conflict(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.qmag_alias_to_canonical = {"Q1": "MQ1"}
        machine._pv_put = Mock(return_value=1)
        machine._pv_get = Mock()
        machine.apply_qmag_xyroll(["Q1", "Q2"], 2., [3., 4.], .001, wait=False)
        self.assertEqual([c.args for c in machine._pv_put.call_args_list], [
            ("MQ1:MAG:DES:X", 2.), ("MQ1:MAG:DES:Y", 3.), ("MQ1:MAG:DES:R", .001),
            ("Q2:MAG:DES:X", 2.), ("Q2:MAG:DES:Y", 4.), ("Q2:MAG:DES:R", .001),
        ])
        machine._pv_get.assert_not_called()
        machine._pv_put.reset_mock()
        with self.assertRaises(ValueError):
            machine.apply_qmag_xyroll(["Q1", "MQ1"], 0., 0., 0.)
        for invalid_y in ([0., np.nan], [1.]):
            with self.assertRaises(ValueError):
                machine.apply_qmag_xyroll(["Q1", "Q2"], 0., invalid_y, 0.)
        machine._pv_put.assert_not_called()

    def test_mover_alias_uses_magnet_supply_for_current(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine._vary_magnet_currents = Mock()
        machine.apply_qmag_current(["MQF1FF", "QD0FF", "QS1X"], [1., 2., 3.])
        machine._vary_magnet_currents.assert_called_once_with(["QF1FF", "QD0FF", "QS1X"], [1., 2., 3.])

    def test_missing_readbacks_and_roll_mismatch_block_followup_current(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.qmag_alias_to_canonical = {}
        machine.get_quadrupoles = Mock(return_value={
            "names": ["QF1FF", "QD0FF"], "xdes": [0., 0.], "ydes": [0., 0.], "rolldes": [0., 0.]})
        machine.apply_qmag_current = Mock()
        for missing, roll_offset in [("TRIM", 0.), ("MAG:X", 0.), ("none", 30.)]:
            with self.subTest(missing=missing, roll_offset=roll_offset):
                machine._pv_put = Mock(return_value=1)
                machine._pv_get = lambda name, default: default if name.endswith(missing) else 0.
                with patch("machine_interfaces_atf2.InterfaceATF2_Ext.time.sleep"), patch(
                        "machine_interfaces_atf2.InterfaceATF2_Ext.time.monotonic", side_effect=range(0, 1000, 60)):
                    with self.assertRaisesRegex(TimeoutError, "QF1FF"):
                        machine.apply_qf1ff_qd0ff(0., 0., roll_offset, .1, 0., 0., 0., 0.)
                machine.apply_qmag_current.assert_not_called()
                if missing == "TRIM":
                    self.assertEqual([c.args for c in machine._pv_put.call_args_list if c.args[0].endswith("TRIM")],
                                     [("QF1FF:TRIM", 1), ("QD0FF:TRIM", 1)])

    def test_retry_trims_only_unconfirmed_movers(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.qmag_alias_to_canonical = {}
        machine._pv_put = Mock(return_value=1)
        busy_then_idle = iter((1., 0., 0.))
        def read(name, default):
            return next(busy_then_idle) if name == "Q2:TRIM" else 0.
        machine._pv_get = read
        with patch("machine_interfaces_atf2.InterfaceATF2_Ext.time.sleep"):
            machine.apply_qmag_xyroll(["Q1", "Q2"], 0., 0., 0., max_attempts=2, attempt_timeout=0)
        self.assertEqual([c.args for c in machine._pv_put.call_args_list if c.args[0].endswith("TRIM")],
                         [("Q1:TRIM", 1), ("Q2:TRIM", 1), ("Q2:TRIM", 0), ("Q2:TRIM", 1)])

    def test_linear_apply_and_restore_validate_all_positions_before_writing(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.linear_matrix = {"Ax": {"S1": (1., 2.), "S2": (3., 4.)}}
        machine._pv_put = Mock(return_value=1)
        bases = {"S1": {"x": 1., "y": 2.}, "S2": {"x": 3., "y": np.nan}}
        with self.assertRaisesRegex(ValueError, "S2"):
            machine.apply_linear_knobs({"Ax": 1.}, base_positions=bases)
        with self.assertRaisesRegex(ValueError, "S2"):
            machine.restore_knob_origin({"linear_base_positions": bases})
        machine._pv_put.assert_not_called()
        bases["S2"]["y"] = 4.
        machine._pv_get = lambda name, default: bases[name.split(":")[0]][name[-1].lower()]
        machine.restore_knob_origin({"linear_base_positions": bases}, use_trim=False, settle_dt=0.)
        self.assertEqual([c.args for c in machine._pv_put.call_args_list], [
            ("S1:MAG:DES:X", 1.), ("S1:MAG:DES:Y", 2.), ("S2:MAG:DES:X", 3.), ("S2:MAG:DES:Y", 4.),
        ])

    def test_rejected_setpoint_does_not_trigger_trim(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.qmag_pv = {}
        machine.qmag_alias_to_canonical = {}
        for failure in (None, -1):
            machine._pv_put = Mock(side_effect=[1, failure])
            with self.assertRaisesRegex(RuntimeError, "Q1:MAG:DES:Y"):
                machine.apply_qmag_xyroll("Q1", 0., 0., 0.)
            self.assertEqual(machine._pv_put.call_count, 2)

    def test_missing_mover_origin_stops_before_motion(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.get_quadrupoles = Mock(return_value={
            "names": ["QF1FF", "QD0FF"], "xdes": [0., np.nan], "ydes": [0., 0.], "rolldes": [0., 0.],
        })
        machine.apply_qmag_xyroll = Mock()
        machine.apply_qmag_current = Mock()
        with self.assertRaisesRegex(ValueError, "QD0FF"):
            machine.apply_qf1ff_qd0ff(1., 0., 0., .1, 0., 0., 0., .1)
        machine.apply_qmag_xyroll.assert_not_called()
        machine.apply_qmag_current.assert_not_called()

    def test_nonlinear_apply_validates_all_targets_before_writing(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.nonlinear_matrix = {"Y": {"A": 1., "B": 1.e308}}
        machine._pv_put = Mock()
        machine._pv_get = Mock(side_effect=[1., np.nan])
        with self.assertRaisesRegex(ValueError, "B"):
            machine.apply_nonlinear_knobs({"Y": 1.})
        self.assertEqual(machine._pv_get.call_args_list, [
            call("A:currentWrite", default=np.nan), call("B:currentWrite", default=np.nan)])
        machine._pv_get.reset_mock()
        for origins in ({"A": 1.}, {"A": 1., "B": None}, {"A": 1., "B": 1.e308}):
            with self.subTest(origins=origins), self.assertRaisesRegex(ValueError, "B"):
                machine.apply_nonlinear_knobs({"Y": 1.}, base_currents=origins)
        machine._pv_get.assert_not_called()
        machine._pv_put.assert_not_called()

    def test_invalid_saved_current_blocks_mixed_restore(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine._pv_put = Mock()
        machine._move_magnets = Mock()
        for currents in ({"A": 1., "B": np.nan}, {"A": 1., "B": "unknown"}, {"A": 1.}, {}):
            snapshot = {"linear_base_positions": {"Q": {"x": 1., "y": 2.}},
                        "nonlinear_magnets": ["A", "B"], "nonlinear_base_currents": currents}
            with self.subTest(currents=currents), self.assertRaisesRegex(ValueError, "B"):
                machine.restore_knob_origin(snapshot)
        machine._move_magnets.assert_not_called()
        machine._pv_put.assert_not_called()

    def test_nonlinear_apply_and_restore_through_physical_readbacks(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.nonlinear_matrix = {"Y": {"A": 2., "B": -1.}}
        state = {"A": 3., "B": 1.}
        events = []
        def read(pv, **kwargs):
            events.append(("read", pv))
            return state[pv.split(":")[0]]
        def write(pv, value):
            events.append(("write", pv))
            state[pv.split(":")[0]] = value
            return 1
        machine._pv_get, machine._pv_put = read, write
        machine.apply_nonlinear_knobs({"Y": 2.}, timeout=0)
        self.assertEqual(state, {"A": 7., "B": -1.})
        self.assertEqual(events[:4], [("read", "A:currentWrite"), ("read", "B:currentWrite"),
                                      ("write", "A:currentWrite"), ("write", "B:currentWrite")])
        self.assertCountEqual(events[4:], [("read", "A:current"), ("read", "B:current")])
        events.clear()
        machine.restore_knob_origin({"nonlinear_base_currents": {"A": 3., "B": 1.}}, current_timeout=0)
        self.assertEqual(state, {"A": 3., "B": 1.})
        self.assertEqual(events[:2], [("write", "A:currentWrite"), ("write", "B:currentWrite")])
        self.assertCountEqual(events[2:], [("read", "A:current"), ("read", "B:current")])

    def test_nonlinear_zero_drop_and_timeout_remain_distinct(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.nonlinear_matrix = {"Y": {"A": 1.}}
        machine._pv_put = Mock(return_value=1)
        machine._pv_get = Mock(return_value=0.)
        with self.assertRaises(CurrentDropToZeroError) as caught:
            machine.apply_nonlinear_knobs({"Y": 1.}, base_currents={"A": 2.}, timeout=0)
        self.assertEqual(caught.exception.magnets, ["A"])
        self.assertEqual(caught.exception.target, {"A": 3.})
        self.assertEqual(caught.exception.readback, {"A": 0.})
        with self.assertRaisesRegex(TimeoutError, "A"):
            machine.apply_nonlinear_knobs({"Y": -5.}, base_currents={"A": 2.}, timeout=0)
        with self.assertRaisesRegex(TimeoutError, "Restore current.*A"):
            machine.restore_knob_origin({"nonlinear_base_currents": {"A": 3.}}, current_timeout=0)

    def test_nonlinear_rejected_write_stops_before_later_magnets(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.nonlinear_matrix = {"Y": {"A": 1., "B": 1., "C": 1.}}
        machine._pv_get = Mock()
        for failure in (None, -1):
            machine._pv_put = Mock(side_effect=[1, failure])
            with self.assertRaisesRegex(RuntimeError, "B:currentWrite"):
                machine.apply_nonlinear_knobs({"Y": 1.}, base_currents={"A": 1., "B": 2., "C": 3.})
            self.assertEqual(machine._pv_put.call_args_list, [call("A:currentWrite", 2.), call("B:currentWrite", 3.)])
        machine._pv_get.assert_not_called()

    def test_manual_knobs_share_origin_and_retry_absolute_targets(self):
        machine = InterfaceATF2_Ext.__new__(InterfaceATF2_Ext)
        machine.nonlinear_matrix = {"A": {"mag": 2}, "B": {"mag": 3}}
        machine._nonlinear_knob_values = {"A": 0., "B": 0.}
        machine._manual_current_origin = None
        state = {"mag:currentWrite": 10.}
        machine._pv_get = lambda name, **kw: state["mag:currentWrite"]
        def write(name, value):
            state[name] = value
            return 1
        machine._pv_put = write
        for knob, value, expected in [("A", 1, 12), ("A", 2, 14), ("B", 1, 17),
                                      ("A", 0, 13), ("B", 0, 10)]:
            machine.set_nonlinear_knob(knob, value)
            self.assertEqual(state["mag:currentWrite"], expected)

        def fail_after_write(name, value):
            state[name] = value
            raise TimeoutError("unconfirmed")
        machine._pv_put = fail_after_write
        with self.assertRaises(TimeoutError):
            machine.set_nonlinear_knob("A", 1)
        self.assertEqual(machine._nonlinear_knob_values["A"], 0)
        machine._pv_put = write
        machine.set_nonlinear_knob("A", 1)
        self.assertEqual(state["mag:currentWrite"], 12)
