#%%

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

#%%

log_0ppm = r"/home/intsampler/code/logging/co2_20261113_151203.csv" 

log_3ppm = r"/home/intsampler/code/logging/co2_20261113_153028.csv" 

log_420ppm = r"/home/intsampler/code/logging/co2_20261113_143914.csv" #it was 430ppm calib gas not 400ppm like the csv says

long_log_0ppm = r"/home/intsampler/code/logging/co2_20261113_154409.csv"


#%%

def load_log(log_path, column="co2_ppm", cut_hours=0.0):
    """Read a dashboard/logger CSV and return (df, t_epoch_s, values).

    cut_hours : drop the first <cut_hours> hours (e.g. the aperture-flush
    transient where the chamber isn't yet saturated with the gas).
    """
    df = pd.read_csv(log_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    t = df["timestamp"].to_numpy().astype("datetime64[s]").astype(float)
    if cut_hours > 0:
        keep = t >= t.min() + cut_hours * 3600.0
        df = df[keep].reset_index(drop=True)
        t = t[keep]
    return df, t, df[column].to_numpy()


def plot_co2_vs_time(log_path, column="co2_ppm", title="", show_raw=False,
                     cut_hours=0.0):
    """Plot a CO2 log column against time.

    log_path : path to the CSV produced by co2_logger/dashboard.
    column   : which column to plot (default 'co2_ppm').
    title    : plot title.
    cut_hours: drop the first <cut_hours> hours (flush transient).
    show_raw : also plot the uncompensated CO2.
    show_raw : also overplot the uncompensated CO2 (if the column exists).
    """
    # full data; only draw a vertical line at the cutoff (cut_hours)
    df, _, _ = load_log(log_path, column, cut_hours=0.0)
    df = df.sort_values("timestamp")

    fig, ax = plt.subplots(figsize=(12, 5))
    ax.plot(df["timestamp"], df[column], lw=0.7, label=column)
    if show_raw and "co2_raw_uc" in df.columns and column != "co2_raw_uc":
        ax.plot(df["timestamp"], df["co2_raw_uc"],
                lw=0.5, alpha=0.6, label="co2_raw_uc")
    if cut_hours > 0:
        cutoff = df["timestamp"].min() + pd.Timedelta(hours=cut_hours)
        ax.axvline(cutoff, color="#b2522a", ls="--", lw=1,
                   label=f"trim {cut_hours:.0f} h")

    ax.set_xlabel("time")
    ax.set_ylabel("CO2 (ppm)")
    ax.set_title(title or column)
    ax.grid(alpha=0.3)
    ax.legend()
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


#%%

def allan_deviation_times(times_epoch, values, mmax_frac=0.25):
    """Overlapping Allan deviation of a sampled series.

    times_epoch : array of measurement times in seconds (or orderable),
    values      : the measured quantity (here CO2 in ppm),
    mmax_frac   : maximum averaging block as a fraction of N.

    Returns (taus_s, adevs). adevs is the Allan deviation in the same
    units as values (ppm), for averaging times taus_s (seconds).
    """
    t = np.asarray(times_epoch, float)
    v = np.asarray(values, float)
    order = np.argsort(t)
    t, v = t[order], v[order]

    dt = float(np.median(np.diff(t)))          # sample interval (s)
    n = len(v)
    mmax = int(mmax_frac * n)
    taus, adevs = [], []
    m = 1
    while m <= mmax:
        block = np.convolve(v, np.ones(m) / m, mode="valid")
        diffs = block[m:] - block[:-m]         # overlapping block means
        if len(diffs) > 0:
            taus.append(m * dt)
            adevs.append(np.sqrt(float(np.mean(diffs ** 2)) / 2.0))
        m *= 2
    return np.array(taus), np.array(adevs)


def allan_best_tau(taus, adevs):
    """Return (tau_opt_s, adev_min_ppm) at the minimum of the ADEV curve."""
    idx = int(np.argmin(adevs))
    return float(taus[idx]), float(adevs[idx])


def plot_allan(long_log_path, column="co2_ppm", title="", mmax_frac=0.25,
               cut_hours=0.0):
    """Plot the Allan deviation vs averaging time, marking its minimum.

    cut_hours: drop the first <cut_hours> hours (flush transient).
    """
    _, t, values = load_log(long_log_path, column, cut_hours)
    taus, adevs = allan_deviation_times(t, values, mmax_frac=mmax_frac)
    tau_opt, adev_min = allan_best_tau(taus, adevs)

    fig, ax = plt.subplots(figsize=(8, 6))
    ax.loglog(taus, adevs, marker="o", ms=4, lw=1.2, label="ADEV")
    ax.axvline(tau_opt, color="#b2522a", ls="--", lw=1)
    ax.axhline(adev_min, color="#b2522a", ls=":", lw=1)
    ax.plot(tau_opt, adev_min, "o", color="#b2522a", ms=7,
            label=f"min: {tau_opt:.0f} s  →  {adev_min:.3f} ppm")
    ax.set_xlabel("averaging time (s)")
    ax.set_ylabel("Allan deviation (ppm)")
    ax.set_title(title or f"Allan deviation — {column}")
    ax.grid(which="both", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    return fig


#%%

CUT_HOURS = 3   #drop the first hours of flush/purge transient

fig = plot_co2_vs_time(long_log_0ppm, title="long log — 0 ppm cal. gas",
                       cut_hours=CUT_HOURS)
plt.show()

#%%

_, t, values = load_log(long_log_0ppm, "co2_ppm", cut_hours=CUT_HOURS)
taus, adevs = allan_deviation_times(t, values)
tau_opt, adev_min = allan_best_tau(taus, adevs)
print(f"Allan deviation minimum (after cutting {CUT_HOURS} h): "
      f"tau = {tau_opt:.0f} s ({tau_opt/60:.1f} min), "
      f"adev = {adev_min:.3f} ppm")

fig = plot_allan(long_log_0ppm, title="Allan deviation — long log 0 ppm",
                 cut_hours=CUT_HOURS)
plt.show()


# %%
