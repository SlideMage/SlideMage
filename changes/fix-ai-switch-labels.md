kind: fixed
reason: direct request: in a narrow assistant the AI switch showed "Lo"/"Cl" and "…nstall a plugin."

In the AI switch (ai_switch.py), "Install a plugin…" was a text button that squeezed the Local | Cloud segments and was
cut off itself in a 380 px assistant; it is now the extension icon with the same tooltip. AI setup's closed boxes and
column heads said "(no route installed)" for a side without a route and cut it off in the 480 px popover; ai_setup.py's
NO_ROUTE is now "Not installed".

NEW:
- In a narrow assistant panel, the Local | Cloud switch shows its labels in full again; installing a plugin is now a puzzle-piece icon next to it.
- AI setup says "Not installed" for a side without an AI route instead of a cut-off text.
