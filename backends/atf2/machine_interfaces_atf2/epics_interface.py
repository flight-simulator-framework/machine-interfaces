"""EPICS operations shared by the ATF2 hardware interfaces."""
import numpy as np
from epics import PV, caget_many

from machine_interfaces.Interfaces.AbstractMachineInterface import AbstractMachineInterface


class ATF2EpicsInterface(AbstractMachineInterface):
    def __init__(self):
        super().__init__()
        self.log = print
        self.ict_names = [
            "gun:GUNcharge", "l0:L0charge", "linacbt:LNEcharge", "linacbt:BTMcharge",
            "ext:EXTcharge", "linacbt:BTEcharge", "BIM:DR:nparticles", "BIM:IP:nparticles",
        ]

    @staticmethod
    def make_safe_float(value, default=np.nan):
        try:
            return float(np.asarray(value).flat[0])
        except (TypeError, ValueError, IndexError, OverflowError):
            return float(default)

    def get_icts(self, names=None):
        if isinstance(names, str):
            names = [names]
        selected = [n for n in self.ict_names if names is None or n in names]
        values = caget_many(selected, timeout=1.0, connection_timeout=1.0) if selected else []
        if values is None or len(values) != len(selected):
            raise RuntimeError("Incomplete ATF2 ICT batch")
        return {"names": selected, "charge": np.array([self.make_safe_float(v) for v in values])}

    def _pv_readback(self, pv_name):
        pv = PV(pv_name)
        return lambda: self.make_safe_float(pv.get())

    def _wait_for_pv_readback(self, pv_name, target, tolerance=1e-3, timeout=10.0):
        return self._wait_for_readback(self._pv_readback(pv_name), target, description=pv_name,
                                       tolerance=tolerance, timeout=timeout)

    def _wait_for_magnet_readback(self, magnet, target, tolerance=1e-4, timeout=1.0, poll_interval=0.05):
        pv_name = f"{magnet}:currentRead"
        return self._wait_for_readback(self._pv_readback(pv_name), target, description=pv_name,
                                       tolerance=tolerance, timeout=timeout, poll_interval=poll_interval)

    @staticmethod
    def _current_commands(names, values):
        names = [names] if isinstance(names, str) else list(names)
        values = np.atleast_1d(np.asarray(values, dtype=float))
        if values.shape != (len(names),) or not np.isfinite(values).all():
            raise ValueError("Expected one finite current per magnet")
        return names, values

    def set_correctors(self, names, corr_vals):
        names, targets = self._current_commands(names, corr_vals)

        # Older LinacBT snapshots can contain the same BT setpoint twice.
        by_name = {}
        for name, target in zip(names, targets):
            if name in by_name and by_name[name] != target:
                raise ValueError(f"Conflicting setpoints for {name}")
            by_name[name] = target

        def attempt():
            confirmed = True
            for name, target in by_name.items():
                PV(f"{name}:currentWrite").put(float(target))
                confirmed &= self._wait_for_magnet_readback(name, target)
            return confirmed

        return self._retry(attempt, ", ".join(names))

    def _vary_magnet_currents(self, names, deltas):
        names, deltas = self._current_commands(names, deltas)
        if len(set(names)) != len(names):
            raise ValueError("Duplicate magnet in relative current command")
        commands = [PV(f"{name}:currentWrite") for name in names]
        targets = [self.make_safe_float(pv.get()) + delta for pv, delta in zip(commands, deltas)]
        if not np.isfinite(targets).all():
            raise ValueError("Cannot compute current targets from nonfinite setpoints")
        for name, pv, target in zip(names, commands, targets):
            pv.put(float(target))
            if not self._wait_for_magnet_readback(name, target):
                raise RuntimeError(f"{name}: current readback did not reach {target}")

    def vary_correctors(self, names, corr_vals):
        self._vary_magnet_currents(names, corr_vals)
