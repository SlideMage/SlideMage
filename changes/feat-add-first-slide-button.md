kind: new
reason: direct request: an empty deck did not show how to create its first slide

The slide list (`ui/workspace/slide_list.py`) shows an "Add first slide" button under its note "This deck has no slides yet."; the note and the button are now above the list, no longer at the bottom of the column. The button runs the same `add_slide()` as the command "Add slide…", which puts the slide right before `\end{document}`. Test: test_slide_list_gui.py (the empty deck's button opens the sheet there, and goes with the deck).

NEW: An empty deck has a button to add its first slide.
- A deck without slides now shows **Add first slide** in the slide list.
