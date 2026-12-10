kind: fixed
reason: direct request: the compile popup showed 100% while the deck was still compiling

A preview rendered during a compile writes into the same log, and `compile_progress.BatchProgress` read its
"PASS: render of" line as the end of the compile job. The compile's worker now logs through
`CompileController.run_log`, which alone moves the progress and the rows; `window.log` and `CompileController.log`
only show a line.

NEW: The compile progress stays right while previews render.
- A preview rendered during a compile no longer makes the progress popup jump to 100%.
