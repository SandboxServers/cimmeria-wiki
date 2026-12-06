# Overlays

Opt-in configuration, one file per experiment. `stack.ps1 up -Overlay <name>` copies `overlays/<name>.php` into `stack/state/overlays-active/`, and `LocalSettings.php` loads every overlay last.

Overlays added so far: none.

Later packets add one line per overlay here, in the form `<name>.php: <packet> <one-line purpose>`.
