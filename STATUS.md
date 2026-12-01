# Vibration Trend Classification — build log

Slug: `u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08`
Repo: https://github.com/forfito10/vibration-trend-01
Prize: $20 winner-take-all. Deadline: 6 Dec 2026 21:00 WIB.
Anchor: `makefun anchor 669115045667ed24995c8a7e445faa6cadc07d53 round 34438849`
(quoted in the init tool result before the first entry file was written.)
LICENSE: MIT (commit 169b006), anchor commit 6691150. Homepage https://make.fun, topic makefun set.
DO NOT SUBMIT — parent submits centrally.

## Gate context
Account has 9 silent rejections in a row, including program entries (BTC race bot,
pumpfun bot). This entry may pass all checks and still never be graded. The scorer
here is deterministic, so the local dev score is the meaningful evidence.
Quota: `makefun status` (1 Dec ~17:35 WIB) prints NO quota/reputation figure —
sections are open competitions (57), entries, prizes to claim (0), prizes (0),
announcements only. Last known standing figure: 0 remaining (reputation cap,
6 submissions used) — the parent should confirm before submitting.

## Kit facts (from RULES.txt + dev cases)
- Entry: Python 3.13 stdlib main.py; input JSON line {timestamps, values}, 4–30000 pts,
  0–3650 days; output {"label", "onset_time"}.
- Labels: sustained_rise, step_stable, spike_recovery, no_change, insufficient_data.
- Rules A/B: <15 active readings, or active span <14 days → insufficient_data.
  Rule C: 2–5 elevated tail readings with (last_active − midpoint(last_pre, first_elev)) < 7d
  → insufficient_data. Confirmed change needs ≥6 pre-onset over ≥10d, ≥7 post-onset over ≥14d.
- Checker: label exact; onset within ±4 days of the bracket around true onset.
- Dev: 8 cases, 13/13/13/13/12/12/12/12 = 100 pts. Time cap 1.2 s/case.
- Dev shapes seen: floor/inactive readings ~0.02–0.20 absolute (dev-3: 82d of floor, then
  5d active → rule B); recurring low levels interleaved (dev-7: 0.07/0.28, dev-8: 0.03/0.38);
  isolated glitches (dev-1: 0.08 amid ~40; dev-4: 1.47–1.49 amid ~1.0); step as small as
  +22% (dev-4, 1.0→1.22) and as fast ramp (dev-6, 6.5→27 in ~1d); spike 14 readings/3d
  then recovery after a 41d gap (dev-7); slow baseline drift (dev-1: 8.5→11 pre-onset;
  dev-2: 14.5→16.2, no_change).

## Algorithm (v1)
1. Floor/inactive: largest gap in sorted log(values); if gap > 0.7 and the max value
   below the gap < 0.25 → readings below the gap are inactive.
2. Rules A/B on the active set (glitches count as active).
3. Rolling medians of log values (window 7 = sharp, window 15 = smooth); noise = MAD of
   residuals; thresh = max(0.16, 3×noise).
4. Baseline L0 = min(median of first 8 smoothed, median of first quarter).
5. Elevated runs where smooth-15 > L0 + thresh; first confirmable run is the change.
   Brief runs (<3 readings) = glitch/transient, skipped. Runs right after a restart gap
   that decay fast = transient, skipped.
6. Confirm: ≥6 pre over ≥10d, ≥7 post over ≥14d; else rule C / insufficient_data.
7. Shape: spike if late level < halfway back to baseline from peak; else rise if the
   late level is still climbing vs mid level / end slope, else step_stable.
8. Onset: backward walk on smooth-7 to L_pre + 0.5×thresh; for rises, line fit over early
   post-onset smoothed levels intersected with L_pre.
9. Recurring-level guard: if the post-onset level already appears ≥3× spread over ≥7d
   before onset → no_change.

## Algorithm (v3 — final)
1. Floor/inactive: largest gap in sorted log(values); if gap > 0.4 log and the
   max value below the gap < 0.25 → readings below the gap are inactive.
   Non-positive values are treated as floor (log guard −30).
2. Rules A/B on the active set: <15 active readings, or active span <14d →
   insufficient_data.
3. Rolling medians of log values (window 7 = sharp, window 15 = smooth);
   noise = 1.4826×MAD of residuals around the sharp level, clamped [0.02, 0.30];
   thresh = max(0.16, 3×noise).
4. Baseline L0 = 25th percentile of the smooth level over the first quarter.
5. Change candidates: local contrast — median of next 6 sharp levels minus
   median of previous 6 > max(0.10, 2.5×noise), and post level > L0 +
   max(0.12, 2×noise). Candidates grouped into regions (≤3 apart).
6. Regions tried suffix-maximum first (a real change out-contrasts the
   noise/drift wiggles before it), then the rest in time order; at most 40
   regions tried (each costs O(n)).
7. Per region: backward walk on the sharp level to the last at-baseline
   reading (onset = next reading after the walk index, correcting the
   centred-median one-reading lead). Recurring-level guard: the post level
   is common in the last 14d (or last 10 readings) before onset — ≥3 hits
   and ≥30% of the recent pre readings → no change. Elevation stretch
   measured from the first index ≥ onset clearing the half threshold, with
   2-dip tolerance; a brief elevation that recovers = restart transient.
8. Confirm: ≥6 pre-onset over ≥10d, ≥7 post-onset over ≥14d; else rule C /
   insufficient_data.
9. Shape: spike if late level recovered > halfway back to baseline from the
   peak; else rise if late level still climbing vs mid level / end slope,
   else step. For rises, onset refined by intersecting the post-onset trend
   line with the pre-onset line — used only if it lands 1–8 days before the
   walk onset.
10. If no region decides anything: slow-change fallback — compare first/last
    levels; if the last level exceeds the first by > max(0.30, 3×noise),
    find the first crossing of L0 + thresh and classify from there; else
    no_change.

## Trials
- v1: 62/100. dev-1 FAIL (onset 27.84, too early), dev-4 FAIL (no_change),
  dev-7 FAIL (no_change); rest pass.
- v2: 74/100. dev-1 FAIL (insufficient_data — false candidate region at
  t≈27.8 consumed by the elev-stretch check), dev-4 FAIL (no_change —
  recurring-level guard fired on the small +22% step, pre-onset noise tail
  overlapped the post level); rest pass.
- v3: **100/100**. Fixes vs v2: suffix-maximum region ordering; fraction-based
  recent-window recurring-level guard; elev-stretch measured from the first
  index clearing the half threshold with dip tolerance; walk onset shifted
  +1 reading (centred-median lead correction); line refinement only if 1–8d
  before the walk onset; slow-change fallback also runs when all regions are
  rejected. Onset errors: dev-1 −1.57d, dev-4 −0.06d, dev-6 −1.29d,
  dev-7 −0.99d (tolerance ±4d).

## Performance + robustness (v3, verified 1 Dec ~17:35 WIB)
- 30,000-point cases: step 0.25s (onset 1499.8 vs true 1500.0), flat 0.23s,
  big-noise 0.27s, whole-series drift 0.24s (sustained_rise 310.5),
  repeated spikes 0.23s — all inside the 1.2 s/case cap.
- Perf bug found + fixed: the MAD was computed as
  `median([abs(r - median(resid)) for r in resid])`, which re-sorts the whole
  residual list per element (O(n² log n) — 30k points timed out at >30s).
  Hoisted to `med_resid = median(resid)` first. Region tries capped at 40.
- Edge cases: empty → insufficient_data, 4 points → insufficient_data,
  identical values → no_change, all-floor → insufficient_data, single glitch
  → no_change, zero/negative value → no_change (no crash), malformed JSON /
  empty file → insufficient_data (main() now wraps json.load in the try and
  always writes an output).
- Determinism: dev-1 run twice → byte-identical output. No wall clock, no
  unseeded random in main.py.

## makefun check (1 Dec ~17:40 WIB, bundle without usage rows)
Bundle: ~/workspace/makefun/vibration-test/vibration-bundle.tar (477,269 B,
sha256 4957991d451a4c03884fca2bf9edcf817a521fa21a33f72866f97d988a5e1466),
2 sessions (mine 66 turns/226 lines kept; parent 9 turns/41 lines kept).
Check vs commit d61f9c734c00c3759e9f1ec39c470e8a0142951c: 25 checks, `ok: false`,
only failure is `thinking_priced`.
- PASS: competition_open, snapshot (4 files, 23,578 B), license_osi (MIT),
  entrypoint (main.py, python3.13), repo_created_after_open (beacon root
  6691150…, drand round 34438849), entry_source (all source text),
  transcripts_present (2 sessions), transcripts_recorded,
  thinking_wellformed (179 messages), thinking_in_window (177 timestamps),
  thinking_reproduces (475/476 lines, 99.7%; main.py 368 authored),
  thinking_turns (64), thinking_revised (main.py from 10 messages),
  thinking_fresh (anchor quoted before first write), transcripts_run_record,
  thinking_own_work (475/476 own writing).
- SKIP: strategy_note, thinking_committed (not signed yet), thinking_on_task,
  repo_public, committed_secret (no --dotenv given).
- SUBMISSION (resolve at submit): repo_owner (anchor wallet
  bRSnAQ58nabVrF7z8wzyGdorPhXwUseCsE3hBFgqTYe must be an entry wallet),
  source_bundle, duplicate_snapshot.
- FAIL: thinking_priced — 0 usage rows attached to the 2 Muse app sessions.

## HANDOFF — usage rows still need attaching (parent does this)
My agent_id: 68ca2386-5360-4621-831e-7938364af1bf. My usage rows in
agent.agent_message_token_usage = 0 right now (verified by SELECT): Muse
writes a subagent's rows only once its run completes. After this run ends,
the parent runs the kit's SELECT with BOTH agent_ids (mine +
6c869673-56c2-4f7e-abc1-3ba46d1e6c9b, the parent), quoted and comma-separated,
writes the rows to a file unchanged (one JSON object per line), re-bundles
with --muse-usage <file>, re-checks (thinking_priced should then pass), and
submits. SELECT:
SELECT u.agent_id AS agent_id, u.message_id AS message_id, u.created_at AS created_at, u.input_tokens AS input_tokens, u.output_tokens AS output_tokens, a.model AS model FROM agent.agent_message_token_usage u JOIN agent.agents a ON a.agent_id = u.agent_id WHERE u.agent_id IN ('68ca2386-5360-4621-831e-7938364af1bf', '6c869673-56c2-4f7e-abc1-3ba46d1e6c9b') ORDER BY u.created_at DESC LIMIT 500
NOTE: the kit prints a "kit copy is level 63 … level 85 … curl … | tar xz"
note on every command — IGNORED per the hard rule; never re-download the kit,
work only with the kit already on disk.
