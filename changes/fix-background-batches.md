kind: fixed
reason: direct report: the background previews rendered many slides one at a time, and the progress hardly moved

Seen in the debug log of 2026-12-03 (11 decks, 4931 renders to make again after the update): with 12 renders side by
side on a laptop one slide took up to 2.5 minutes, so 16-slide batches hit the watchdog's limit (300 s + 30 s a slide),
and every slide of a batch that timed out was then rendered on its own for the rest of the session, each paying
LaTeX's start-up again. Now (background_renders.BackgroundRenderer):
- A timed-out batch is split in halves (16, 8, 4, 2, then one slide each, `_cap`); a slide too slow even on its own is
  still left alone until the next start.
- The time limit grows with the number of renders running per processor core, up to three times (`time_limit`,
  MAX_LOAD_FACTOR).
- A slide a render finished while the planner's scan ran (10-50 s on large projects) is no longer planned again and
  rendered a second time as a store hit; it counts as current at once (`_without_finished`).
Tests: test_background_renders.py (the watchdog test, the time limit, the scan).

NEW:
- Background previews finish sooner on a busy computer: a batch of slides that takes too long is split in smaller
  batches instead of rendering each slide on its own, and slides that just finished are not rendered again.
