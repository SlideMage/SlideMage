kind: fixed
reason: direct request: move the About tab of Settings to the right, switching it with Extensions

The Settings sheet (`ui/dialogs/settings.py`) has Extensions before About: `PLUGINS` and `ABOUT` swap their numbers, so
the plugins' own tabs now follow About. README.md and the tab-order tests follow.

NEW: About is now the last of SlideMage's own tabs in Settings.
- In Settings, the Extensions and About tabs have swapped places.
