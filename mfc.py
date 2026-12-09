#%%
import time

import propar


class MFC:
    """
    EL FLOW Prestige FG201CV Mass Flow Controller
    MFC is configured for 0–500 mln/min

    Main functions:
        get_flow()        - Read the current measured flow.
        get_setpoint()    - Read the current flow setpoint.
        get_capacity()    - Read the configured maximum capacity.
        get_unit()        - Read the configured flow unit.
        set_flow(flow)    - Set the desired flow.
        stop_flow()       - Set the flow setpoint to zero.
        get_status()      - Return the current MFC status.
    """
    def __init__(
        self,
        port="/dev/ttyUSB0",
        address=128,
        channel=1,
        baudrate=38400,
    ):
        self.port = port
        self.address = address
        self.channel = channel
        self.baudrate = baudrate

        self.instrument = propar.instrument(
            self.port,
            address=self.address,
            baudrate=self.baudrate,
            channel=self.channel,
        )

        self.capacity = 500.00
        self.unit = "mln/min"
        try:
            capacity = self.get_capacity()
            if capacity:
                self.capacity = float(capacity)
        except Exception:
            pass

    def get_serial(self):
        """Read serial number."""
        serial = self.instrument.readParameter(1)
        return serial.strip("\x07")

    def get_control_mode(self):
        """Read the setpoint source (parameter 12, cntrlmode).

        0 = BUS/RS-232, 1 = analog input, 11 = keyboard OR BUS,
        18 = RS-232 setpoint.
        """
        return self.instrument.readParameter(12)

    def set_control_mode(self, mode):
        """Set the setpoint source (parameter 12, cntrlmode)."""
        return self.instrument.writeParameter(12, mode)

    def enable_remote_setpoint(self, mode=0):
        """Point the setpoint at the digital BUS/RS-232 register.

        Default mode 0 = BUS setpoint; the instrument remembers this
        setting even after power cycling.
        """
        if self.instrument.writeParameter(12, mode):
            return self.get_control_mode()
        raise RuntimeError("Failed to set MFC control mode.")

    def get_flow(self):
        """Return measured flow in ml/min
        Normally returns flow as raw 0-32000 counts (full scale
        = the configured capacity)
        """
        counts = self.instrument.read(1, 0, 34)
        if counts is None:
            # transient bus glitch: retry once
            time.sleep(0.05)
            counts = self.instrument.read(1, 0, 34)
        if counts is None:
            return None
        return counts / 32000.0 * self.capacity

    def get_setpoint(self):
        return self.instrument.read(33, 3, 65)

    def get_capacity(self):
        return self.instrument.read(1, 13, 65)

    def get_unit(self):
        return self.instrument.read(1, 31, 96)

    def set_flow(self, flow):
        if flow < 0:
            raise ValueError("Flow cannot be negative.")

        if flow > self.capacity:
            raise ValueError(
                f"Flow {flow} exceeds MFC capacity "
                f"of {self.capacity} {self.unit}."
            )

        # Always point the setpoint source at the digital BUS/RS-232
        # register so the dashboard is authoritative. The front panel can
        # otherwise sit in local/manual mode and override serial setpoint
        # writes (flow briefly follows then reverts).
        self.set_control_mode(0)

        success = self.instrument.write(33, 3, 65, float(flow))

        if not success:
            raise RuntimeError("Failed to write flow setpoint.")

        return self.get_setpoint()

    def stop_flow(self):
        return self.set_flow(0)

    def get_counter(self):
        """Return the accumulated gas volume passed through the MFC.

        Returns (value, unit) e.g. (1234.5, 'ln') for liters. This is the
        instrument's built-in flow totalizer.
        """
        value = self.instrument.readParameter(122)  # Counter Value
        unit = self.instrument.readParameter(128)   # Counter Unit
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 0.0
        return value, (unit or "ln").strip()

    def reset_counter(self):
        """Reset the accumulated gas counter to zero.

        Uses the Reset parameter (ProPar 115/8) with value 1
        (reset counter value, no mode change).
        """
        return self.instrument.writeParameter(114, 1)

    def get_status(self):
        counter, counter_unit = self.get_counter()
        return {
            "serial": self.get_serial(),
            "flow": self.get_flow(),
            "setpoint": self.get_setpoint(),
            "capacity": self.get_capacity(),
            "unit": self.get_unit(),
            "counter": counter,
            "counter_unit": counter_unit,
        }

if __name__ == "__main__":
    mfc = MFC()




# %%
