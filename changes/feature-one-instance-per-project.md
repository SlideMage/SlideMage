kind: new
reason: direct request: one SlideMage per project, a project picker when the project is already open elsewhere

One SlideMage per project (instances.py). A process claims its project before its window opens: an OS lock
(filelock.build_lock) on <config>/instances/<project id>.lock, held for the life of the process (a crash releases
it too), with <project id>.json beside it naming the process, its local server and its program. When another
SlideMage holds the project, cli.py (_claim_project) shows the project picker (OpenProjectSheet, new `blocked`
argument) instead of opening it a second time. The picker, at startup and from "Open project…", marks a project
open in another window ("open in another window"), turns its row off and refuses it through "Open folder…" as
well; "Go to that window" asks the other SlideMage over a QLocalServer (instances.serve, bring_forward) to bring
its window to the front (WorkspaceWindow.bring_to_front) and ends this one. Two different projects still open side
by side. A restart on the same project (an update, new plugins) starts the new process before the old one has
ended: relaunch_with_project names the old process in SLIDEMAGE_RELAUNCHED_FROM, and the new one waits up to 60 s
for that process's claim instead of showing the picker. The update helper of the folder build
(updater.swap_script, spawn_folder_swap) now waits for every SlideMage window of the same installation, not only
the one that installed the update, since those keep the folder in use and the swap failed; the "Update installed"
question names the other open projects. Tests: tests/test_instances.py.

NEW: A project opens in one SlideMage window at a time.
- Starting SlideMage on a project that is already open in another SlideMage window shows the project picker, so you can open a different project instead, or go to the window that has it.
- The project picker marks projects that are open in another window, and they can't be opened a second time.
- An update installs once every SlideMage window is closed, and the update question says which other projects are still open.
