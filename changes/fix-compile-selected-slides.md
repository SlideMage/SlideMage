kind: fixed
reason: direct request: "Compile PDF of selected slides" returned a PDF of the whole deck

compile_actions.compile_slides took the build setting "Pages replace theirs in the full PDF" (on by default), so
the pages were swapped into the whole-deck PDF and that PDF was opened. It now sets CompileJob.separate_pages:
the pages go to "<pdf>-pages-....pdf" and the whole-deck PDF is left alone. compile_status.RunStatus also takes a
page compile's PDF from its PASS line, so auto-open and "Open PDF" open the pages file (with the setting off they
opened the whole-deck PDF too). Tests in test_compile_flow_gui.py.

NEW: "Compile PDF of selected slides" gives a PDF of just those slides.
- "Compile PDF of selected slides" now creates and opens a PDF with only the selected slides and leaves the whole-deck PDF unchanged.
- A page compile that writes a separate PDF now opens that PDF instead of the whole-deck one.
