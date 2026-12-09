#%%
# Run a flow profile on one MFC: a sequence of (setpoint, duration) steps.
#
# Example (the 6-step measurement, 30 min each):
#   python3 measure_profile.py --mfc 1 \
#       --setpoints 40,70,100,140,170,200 \
#       --minutes 30,30,30,30,30,30
#
# Each step sets the flow and holds it for its duration, then the next
# step starts. Any step can have its own duration (just give a matching
# --minutes list). Flow is set to 0 at the end.
#
# Note: this runs for the full duration, e.g. 6 x 30 min = 3 hours.

import argparse
import time

from config import make_mfc, make_mfc2, make_mfc3

FACTORIES = {"1": make_mfc, "2": make_mfc2, "3": make_mfc3}


def set_flow_retry(mfc, value, attempts=8, wait=1.0):
    """Set the flow, retrying on transient serial failures."""
    for attempt in range(attempts):
        try:
            mfc.set_flow(value)
            return
        except Exception as exc:
            if attempt == attempts - 1:
                raise RuntimeError(f"set_flow({value}) failed after {attempts} attempts: {exc}")
            time.sleep(wait)


def run_profile(mfc, setpoints, minutes):
    """Execute the flow profile on an already-open MFC."""
    set_flow_retry(mfc, 0)
    for index, (setpoint, duration) in enumerate(zip(setpoints, minutes), 1):
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] step {index}/{len(setpoints)}: "
              f"set flow {setpoint} ml/min for {duration} min")
        set_flow_retry(mfc, setpoint)
        time.sleep(duration * 60.0)
        try:
            measured = mfc.get_flow()
        except Exception:
            measured = None
        print(f"[{time.strftime('%H:%M:%S')}] step {index} done "
              f"(last measured flow: {measured})")
    set_flow_retry(mfc, 0)
    print(f"[{time.strftime('%H:%M:%S')}] profile finished; flow set to 0")


def main():
    parser = argparse.ArgumentParser(description="Run a flow profile on an MFC.")
    parser.add_argument("--mfc", choices=["1", "2", "3"], required=True,
                        help="MFC number: 1, 2 or 3")
    parser.add_argument("--setpoints", required=True,
                        help="comma-separated flow setpoints in ml/min, "
                             "e.g. 40,70,100,140,170,200")
    parser.add_argument("--minutes", required=True,
                        help="comma-separated durations in minutes per "
                             "setpoint, e.g. 30,30,30,30,30,30 "
                             "(or a single value applied to all)")
    args = parser.parse_args()

    setpoints = [float(x) for x in args.setpoints.split(",")]
    minutes = [float(x) for x in args.minutes.split(",")]
    if len(minutes) == 1 and len(setpoints) > 1:
        minutes = minutes * len(setpoints)
    if len(minutes) != len(setpoints):
        parser.error("--setpoints and --minutes must have the same length "
                     "(or one duration for all).")

    mfc = FACTORIES[args.mfc]()
    try:
        run_profile(mfc, setpoints, minutes)
    finally:
        try:
            mfc.set_flow(0)
        except Exception:
            pass


if __name__ == "__main__":
    main()