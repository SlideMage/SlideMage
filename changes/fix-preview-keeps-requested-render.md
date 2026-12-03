kind: fixed
reason: direct report: a Render now often had to be clicked twice; the first render showed, then the preview went back to "Previous render · Unknown revision"

The debug log of 2026-12-03 showed the first render finishing without error and the second click finding it in the
store in half a second. A finished render is stored only when none of its inputs changed while it ran
(render_key.Resolver.publishable compares their times with its start: a save, a sync client or a background render
of the slide's other views can touch one). When it was not stored, the store's answer for the slide was its older
record, and preview_view._show_selected_page preferred any store answer to the render just made, so the new picture
was replaced by the old one. The render made in the pane, of exactly the text on show, now stays unless the store
has a current record; it is labelled Temporary preview until it is stored. Why a render was not stored now goes to
the debug log (render_key.Resolver.unpublishable_reason, logger slidemage.preview), with the file that changed.
Tests: test_preview_queue.py (test_a_fresh_render_the_store_did_not_keep_stays_on_show), test_render_key.py.

NEW:
- Render now no longer has to be clicked twice: a render that finished no longer gives way to an older one.
