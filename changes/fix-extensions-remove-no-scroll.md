kind: fixed
reason: direct request: removing a plugin in Settings > Extensions threw the tab back up (installing was fixed in #58)

settings_plugins: remove_plugin, remove_theme and remove_citation rebuild their rows inside `PluginsTab._keeping_place`,
which takes the focus off the clicked button and afterwards puts the section's heading back where it was on screen (the
rows' rebuild clamped the scroll position, and the restart banner appearing above shifted the page).

NEW: Removing an extension keeps your place in Settings > Extensions.
- Removing a plugin, theme or citation format no longer moves Settings > Extensions up: the section stays where it was.
