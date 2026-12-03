kind: new
reason: direct request: "let SlideMage warn whenever a font is missing or not listed and offer to fix it"; the Waseda deck stopped on a missing TeX Gyre Termes although tex-gyre was installed

fontspec stops a compile with "The font "X" cannot be found" both when the font is not installed and when it is
installed but luaotfload's font-name index was built before it came. New font_fix.py reads the font names from a
log or an error line (missing_fonts), knows the TeX packages of common free fonts (KNOWN: TeX Gyre, TeX Gyre Math,
Latin Modern, Open Sans, Carlito, Fira, Libertinus, Source Sans Pro, Noto, Roboto, Lato) and sorts the names after
`luaotfload-tool --update` into found, installable and unknown (diagnose). ui/font_fix_ui.py runs that in a busy
sheet, offers the install through tex_needs_ui's question (MiKTeX, tlmgr, or the command for apt/dnf), refreshes the
index after the install and renders again; for fonts it cannot get it says how to install them. The Preview's status
line says "Font missing" and shows a Fix fonts… button (preview_view.py); a deck compile that stops on a missing font
gets a Fix fonts… action on its toast (compile_display.py). Tests: test_font_fix.py,
test_centre_gui.py::test_a_render_that_lacks_a_font_offers_to_fix_it.

NEW: SlideMage tells you when a slide or deck stops because a font is missing, and offers to fix it.
- The preview says "Font missing" and has a Fix fonts… button; a failed deck compile offers the same.
- Fix fonts… updates LuaLaTeX's list of fonts, which is often all that is needed for a font that is already installed.
- For common free fonts (TeX Gyre, Open Sans, Fira, Libertinus, Noto and others) it offers to install the TeX package; for other fonts it says how to install them yourself.
