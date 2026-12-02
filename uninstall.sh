#!/bin/sh
# Remove DATAC's installed launcher, icons and standalone executable.
set -eu

data_dir=${XDG_DATA_HOME:-"$HOME/.local/share"}
app_id=io.github.seriewyn.datac

rm -f -- "$data_dir/applications/$app_id.desktop" \
    "$data_dir/icons/hicolor/scalable/apps/$app_id.svg" \
    "$data_dir/icons/hicolor/48x48/apps/$app_id.png" \
    "$data_dir/$app_id/datac"
rmdir -- "$data_dir/$app_id" 2>/dev/null || true

printf '%s\n' 'DATAC was removed. Preferences and acquisition files are still available.'
