"""Vibration trend classification and onset estimation (make.fun entry).

Reads one JSON line {timestamps, values} per .in file in MAKEFUN_INPUT_DIR
(default /input) and writes {"label", "onset_time"} per .out file in
MAKEFUN_OUTPUT_DIR (default /output), same stem.

Method (all deterministic, stdlib only, log-space):
  1. Floor/inactive readings: the largest gap in sorted log(values); if the
     gap is > 0.4 log units and every value below it is < 0.25, those
     readings are inactive floor readings and are excluded.
  2. Rules A/B on the active set: < 15 active readings, or active span
     < 14 days -> insufficient_data.
  3. Robust levels: rolling medians of log values (window 7 sharp, window 15
     smooth); noise from the MAD of residuals around the sharp level.
  4. Baseline L0 = 25th percentile of the smooth level over the first
     quarter (changes are upward, so the baseline is the low side).
  5. Change candidates: a local contrast test -- the median of the next 6
     sharp levels minus the median of the previous 6 must exceed
     max(0.10, 2.5*noise), and the post level must exceed L0 + max(0.12,
     2*noise). This separates abrupt changes from slow baseline drift.
  6. Onset: backward walk on the sharp level to the last at-baseline
     reading; for rises, the intersection of a line over the whole
     post-onset levels with a line over the pre-onset levels.
  7. Confirmation: >= 6 pre-onset readings over >= 10 days, >= 7
     post-onset readings over >= 14 days; otherwise rule C /
     insufficient_data.
  8. Shape: spike if the late level recovered most of the way back to the
     baseline (peak from the sharp level); else rise if the level is still
     climbing late; else step.
"""

import json
import math
import os
import statistics

LABELS = ("sustained_rise", "step_stable", "spike_recovery", "no_change",
          "insufficient_data")

FLOOR_GAP = 0.4          # min log gap that can separate floor from active
FLOOR_MAX = 0.25         # a floor reading is always below this absolute value
MIN_THRESH = 0.16        # min departure threshold (log)
SMOOTH_SHORT = 7         # rolling-median window (readings) for timing
SMOOTH_LONG = 15         # rolling-median window (readings) for levels
RISE_LATE_MIN = 0.10     # late-vs-mid level rise that still counts as rising
RECOVERY_HALF = 0.5      # late level within this fraction of peak->baseline


def median(vals):
    return statistics.median(vals)


def quantile(vals, q):
    s = sorted(vals)
    if not s:
        return 0.0
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def rolling_median(xs, win):
    n = len(xs)
    half = win // 2
    out = []
    for i in range(n):
        lo = i - half
        if lo < 0:
            lo = 0
        hi = i + half + 1
        if hi > n:
            hi = n
        out.append(median(xs[lo:hi]))
    return out


def floor_mask(values):
    """True for readings that are low inactive (floor) readings."""
    n = len(values)
    logs = sorted(math.log(v) if v > 0 else -30.0 for v in values)
    best_gap = 0.0
    best_at = -1
    for i in range(n - 1):
        gap = logs[i + 1] - logs[i]
        if gap > best_gap:
            best_gap = gap
            best_at = i
    if best_at < 0 or best_gap <= FLOOR_GAP:
        return [False] * n
    cut = math.exp(logs[best_at])
    if cut >= FLOOR_MAX:
        return [False] * n
    return [v <= cut for v in values]


def line_fit(ts, ys):
    """Least-squares line; returns (slope, intercept) or None."""
    n = len(ts)
    if n < 2:
        return None
    mt = sum(ts) / n
    my = sum(ys) / n
    sxx = sum((t - mt) ** 2 for t in ts)
    if sxx <= 0:
        return None
    sxy = sum((t - mt) * (y - my) for t, y in zip(ts, ys))
    slope = sxy / sxx
    return slope, my - slope * mt


class Ctx(object):
    """Shared per-case state."""

    def __init__(self, ta, va):
        self.ta = ta
        self.va = va
        self.na = len(ta)
        self.la = [math.log(x) for x in va]
        self.s_short = rolling_median(self.la, SMOOTH_SHORT)
        self.s_long = rolling_median(self.la, SMOOTH_LONG)
        resid = [self.la[i] - self.s_short[i] for i in range(self.na)]
        med_resid = median(resid)
        mad = median([abs(r - med_resid) for r in resid])
        noise = 1.4826 * mad
        self.noise = min(0.30, max(0.02, noise))
        self.thresh = max(MIN_THRESH, 3.0 * self.noise)
        qn = max(8, self.na // 4)
        self.l0 = quantile(self.s_long[:qn], 0.25)
        self.contrast_min = max(0.10, 2.5 * self.noise)
        self.level_min = max(0.12, 2.0 * self.noise)


def walk_onset(ctx, c, l_pre):
    """First index at/after the last at-baseline reading before c."""
    h = l_pre + 0.5 * ctx.thresh
    j = c - 1
    while j >= 0 and ctx.s_short[j] > h:
        j -= 1
    return j + 1


def finish_change(ctx, onset_idx, label_hint=None):
    """Classify shape and refine onset for a confirmed change at onset_idx."""
    ta, la, ss, sl = ctx.ta, ctx.la, ctx.s_short, ctx.s_long
    na = ctx.na
    a = onset_idx
    lo = a - 8
    if lo < 0:
        lo = 0
    l_pre = median(ss[lo:a]) if a > lo else ctx.l0

    t0, t1 = ta[a], ta[-1]
    span = t1 - t0
    thirds = [[], [], []]
    for k in range(a, na):
        frac = (ta[k] - t0) / span if span > 0 else 0.0
        thirds[0 if frac < 1.0 / 3 else (1 if frac < 2.0 / 3 else 2)].append(la[k])
    l_early = median(thirds[0]) if thirds[0] else ctx.l0
    l_mid = median(thirds[1]) if thirds[1] else l_early
    l_late = median(thirds[2]) if thirds[2] else l_mid
    l_peak = max(ss[a:]) if a < na else l_late

    if (l_late - ctx.l0) < RECOVERY_HALF * (l_peak - ctx.l0) \
            and (l_peak - ctx.l0) > ctx.thresh:
        label = "spike_recovery"
    else:
        rise_thresh = max(RISE_LATE_MIN, 1.5 * ctx.noise)
        tail = [k for k in range(a, na) if ta[k] >= t1 - 0.25 * span]
        slope_end = 0.0
        if len(tail) >= 3:
            fit = line_fit([ta[k] for k in tail], [ss[k] for k in tail])
            if fit is not None:
                slope_end = fit[0]
        if (l_late - l_mid > rise_thresh
                or (slope_end * span > 0.35 and l_late - l_early > 0.15)):
            label = "sustained_rise"
        else:
            label = "step_stable"

    # The walk lands one reading before the first elevated reading (the
    # centred median needs a majority of elevated readings), so the walk
    # onset time is the next reading after the walk index.
    widx = walk_onset(ctx, a, l_pre) if a > 0 else a
    onset = ta[min(widx + 1, na - 1)]
    if label == "sustained_rise":
        # Intersect the post-onset trend line with the pre-onset line.
        pre_n = min(10, a)
        post_n = min(30, na - a)
        f_pre = line_fit(ta[a - pre_n:a], ss[a - pre_n:a]) \
            if pre_n >= 3 else None
        f_post = line_fit(ta[a:a + post_n], ss[a:a + post_n]) \
            if post_n >= 3 else None
        if f_pre is not None and f_post is not None:
            sp, bp = f_post
            sq, bq = f_pre
            if abs(sp - sq) > 0.008 and sp > 0.001:
                cross = (bq - bp) / (sp - sq)
                walk_t = onset
                # The line only corrects a late walk: use it when it lands
                # clearly earlier than the walk, and not absurdly so.
                if walk_t - 8.0 <= cross < walk_t - 1.0:
                    onset = cross
    if onset < ta[0]:
        onset = ta[0]
    if onset > ta[-1]:
        onset = ta[-1]
    return label, round(float(onset), 4)


def handle_candidate(ctx, c):
    """Decide one candidate region starting at index c.

    Returns (label, onset) to finish, or None to try the next region.
    """
    ta, la, ss = ctx.ta, ctx.la, ctx.s_short
    na = ctx.na
    lo = c - 8
    if lo < 0:
        lo = 0
    l_pre = median(ss[lo:c]) if c > lo else ctx.l0
    a = walk_onset(ctx, c, l_pre)
    if a >= na:
        return None

    # Recurring-level guard: the post-onset level is already common in the
    # readings just before the onset -> no new change.
    post_level = median(la[a:])
    recent = [k for k in range(a) if ta[k] >= ta[a] - 14.0]
    if len(recent) < 10:
        recent = list(range(max(0, a - 10), a))
    hits = [k for k in recent if abs(la[k] - post_level) <= 0.08]
    if len(hits) >= 3 and len(hits) / max(1, len(recent)) >= 0.3:
        return None

    pre_n = a
    pre_span = (ta[a - 1] - ta[0]) if a > 0 else 0.0
    post_n = na - a
    post_span = ta[-1] - ta[a]

    # How long does the elevation last? From the first index at/after the
    # onset where the sharp level clears the half threshold, walk forward
    # while it stays there (tolerating up to 2 consecutive dips).
    h = l_pre + 0.5 * ctx.thresh
    s0 = a
    while s0 < na and ss[s0] <= h:
        s0 += 1
    if s0 >= na:
        return None  # the elevation never materialised: noise
    e = s0
    dips = 0
    last_up = s0
    while e < na:
        if ss[e] > h:
            last_up = e
            dips = 0
        else:
            dips += 1
            if dips > 2:
                break
        e += 1
    elev_len = last_up - s0 + 1
    elev_days = ta[last_up] - ta[s0]
    recovered = last_up < na - 1

    if pre_n < 6 or pre_span < 10.0:
        # Unconfirmable departure: a transient that recovers is skipped;
        # one running to the end leaves no confirmable change.
        if recovered:
            return None
        return "insufficient_data", None
    if post_n >= 7 and post_span >= 14.0:
        if recovered and (elev_len < 4 or elev_days < 2.0):
            # Brief elevation that recovers: a restart transient.
            return None
        return finish_change(ctx, a)
    # Post group too short for confirmation.
    elev = [k for k in range(a, na) if la[k] > ctx.l0 + ctx.thresh]
    core = [k for k in elev if (k - 1) in elev or (k + 1) in elev]
    if len(core) <= 1:
        return None  # lone glitch / brief transient
    if 2 <= len(core) <= 5:
        # Rule C: tail-only departure; restart transients do not trigger it.
        gap_before = ta[a] - ta[a - 1] if a > 0 else 0.0
        if gap_before > 5.0:
            return None
        t_last_pre = ta[a - 1]
        mid = 0.5 * (t_last_pre + ta[core[0]])
        if ta[-1] - mid < 7.0:
            return "insufficient_data", None
        return "insufficient_data", None
    return "insufficient_data", None


def classify(t, v):
    """Return (label, onset_time or None). t and v are parallel lists."""
    n = len(t)
    if n < 4:
        return "insufficient_data", None
    # Whole series at floor level -> nothing active was ever recorded.
    if median(v) < 0.15 and max(v) < 0.3:
        return "insufficient_data", None

    is_floor = floor_mask(v)
    ta = [t[i] for i in range(n) if not is_floor[i]]
    va = [v[i] for i in range(n) if not is_floor[i]]
    na = len(ta)
    if na < 15:
        return "insufficient_data", None
    if ta[-1] - ta[0] < 14.0:
        return "insufficient_data", None

    ctx = Ctx(ta, va)

    # Candidate onsets: local contrast between the 6 sharp levels before
    # and after each index.
    cand = []
    for i in range(6, na - 5):
        pre6 = median(ctx.s_short[i - 6:i])
        post6 = median(ctx.s_short[i:i + 6])
        if post6 - pre6 > ctx.contrast_min \
                and post6 > ctx.l0 + ctx.level_min:
            cand.append(i)
    regions = []
    for i in cand:
        if regions and i - regions[-1][-1] <= 3:
            regions[-1].append(i)
        else:
            regions.append([i])
    if not regions:
        return no_change_fallback(ctx)
    # A region's strength is its max contrast. Try suffix-maximum regions
    # first (a real change out-contrasts the noise/drift wiggles before it);
    # the rest are tried afterwards, in time order.
    def region_contrast(region):
        best = 0.0
        for i in region:
            pre6 = median(ctx.s_short[i - 6:i])
            post6 = median(ctx.s_short[i:i + 6])
            if post6 - pre6 > best:
                best = post6 - pre6
        return best

    strengths = [region_contrast(r) for r in regions]
    suffix_max = []
    best_after = 0.0
    for k in range(len(regions) - 1, -1, -1):
        suffix_max.append(strengths[k] >= best_after)
        if strengths[k] > best_after:
            best_after = strengths[k]
    suffix_max.reverse()
    order = [k for k in range(len(regions)) if suffix_max[k]]
    order += [k for k in range(len(regions)) if not suffix_max[k]]
    # Belt and braces: each candidate costs O(n), so cap the number tried.
    # The strongest (suffix-max) regions go first, so a real change is
    # tried long before the cap.
    for k in order[:40]:
        res = handle_candidate(ctx, regions[k][0])
        if res is not None:
            return res
    # Every region was rejected as noise/transient, but a slow change may
    # still be hiding underneath: compare the first and last levels.
    return no_change_fallback(ctx)


def no_change_fallback(ctx):
    """A slow change no local contrast caught: compare first/last levels."""
    ta = ctx.ta
    na = ctx.na
    first10 = median(ctx.s_short[:10])
    last10 = median(ctx.s_short[-10:])
    if last10 - first10 > max(0.30, 3.0 * ctx.noise):
        a = None
        for i in range(6, na - 5):
            if median(ctx.s_short[i:i + 5]) > ctx.l0 + ctx.thresh:
                a = i
                break
        if a is not None:
            pre_n = a
            pre_span = (ta[a - 1] - ta[0]) if a > 0 else 0.0
            if pre_n >= 6 and pre_span >= 10.0 \
                    and (na - a) >= 7 and (ta[-1] - ta[a]) >= 14.0:
                return finish_change(ctx, a)
            return "insufficient_data", None
    return "no_change", None


def process(data):
    t = data["timestamps"]
    v = data["values"]
    label, onset = classify(t, v)
    return {"label": label, "onset_time": onset}


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
    except OSError:
        names = []
    os.makedirs(out_dir, exist_ok=True)
    for name in names:
        stem = name[:-3]
        try:
            with open(os.path.join(in_dir, name), "r", encoding="utf-8") \
                    as fh:
                data = json.load(fh)
            ans = process(data)
        except Exception:
            # Unreadable or pathological input: still emit an answer.
            ans = {"label": "insufficient_data", "onset_time": None}
        with open(os.path.join(out_dir, stem + ".out"), "w",
                  encoding="utf-8") as fh:
            fh.write(json.dumps(ans) + "\n")


if __name__ == "__main__":
    main()
