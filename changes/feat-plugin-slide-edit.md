kind: new
reason: direct request: a plugin API for reading and editing a slide's text

Plugin API 1 additions: Host.slide_text(path) and Host.edit_slide_text(path, change) (plugin_api.py, "Since
SlideMage 1.2."), implemented in plugins/host.py. slide_text reads the Source view's buffer when the slide is open
there (the window's GuiWorkspace, found through the new optional HostUi.edit_workspace(ctx) in ui/plugin_ui.py, used
only for a window of the same project), else the file, always with "\n" line endings. edit_slide_text refuses a
frozen version (EditRefusedError, before change is called) and a change to the protected parts (protected_problem);
an open slide gets the change in its buffer as one undo step (Workspace.apply_to_buffer, which keeps the "+" on the
version line); otherwise slide_versioning.save_slide writes it with the file's line endings, a backup and the "+", a
file changed on disk meanwhile raising StaleFileError, and alt_images.flag_edited_sources and Workspace.file_changed
run as after the assistant's disk edits. The edit is the user's own: no ai_review mark. tests/fixtures/plugin_api_1.json
records the additions; docs/PLUGIN_GUIDE.md has a section "Reading and editing a slide". Tests:
tests/test_plugin_slide_edits.py (reading current and frozen files, the disk save with line endings, "+" and backup,
no change writes nothing, protected parts and frozen versions refused, exceptions from change, a stale file, only
slide files of the project, the open buffer as one undo step with unsaved typing kept, a window of another project not
used).

NEW: Plugins can read and change a slide's text.
- Plugins can now read a slide as you see it in the editor, unsaved changes included, and change it: an open slide
  changes in the editor, where Ctrl+Z takes the change back.
