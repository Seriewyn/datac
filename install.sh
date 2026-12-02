#!/bin/sh
# Install DATAC and its application-menu entry for the current Linux user.
set -eu

if [ "$#" -gt 1 ]; then
    printf '%s\n' 'Usage: sh install.sh [--source]' >&2
    exit 2
fi
case "${1:-}" in
    -h|--help)
        printf '%s\n' 'Usage: sh install.sh [--source]' \
            'Install the standalone files alongside this script, or launch a source checkout with --source.'
        exit 0 ;;
    ''|--source) ;;
    *)
        printf '%s\n' 'Usage: sh install.sh [--source]' >&2
        exit 2 ;;
esac

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
data_dir=${XDG_DATA_HOME:-"$HOME/.local/share"}
app_id=io.github.seriewyn.datac
app_dir=$data_dir/$app_id
desktop_file=$data_dir/applications/$app_id.desktop

# Desktop Exec arguments use their own quoting rules. Percent signs introduce field codes.
exec_argument() {
    printf '"'
    printf '%s' "$1" | sed 's/\\/\\\\\\\\/g; s/["$\x60]/\\\\&/g; s/%/%%/g'
    printf '"'
}

if [ "${1:-}" = --source ]; then
    launcher=$script_dir/datac-env/bin/python
    entry_point=$script_dir/src/main.py
    svg=$script_dir/src/resources/logo.svg
    png=$script_dir/src/resources/logo-48.png
    work_dir=$script_dir/src
    if [ ! -x "$launcher" ] || [ ! -f "$entry_point" ]; then
        printf '%s\n' 'Set up datac-env in the source checkout before running sh install.sh --source.' >&2
        exit 1
    fi
    exec_line="$(exec_argument "$launcher") $(exec_argument "$entry_point")"
else
    executable=$script_dir/datac
    svg=$script_dir/datac.svg
    png=$script_dir/datac-48.png
    work_dir=$HOME
    launcher=$app_dir/datac
    if [ ! -f "$executable" ]; then
        printf '%s\n' 'The standalone executable (datac) must be alongside install.sh.' >&2
        exit 1
    fi
    exec_line=$(exec_argument "$launcher")
fi

for icon in "$svg" "$png"; do
    if [ ! -f "$icon" ]; then
        printf 'Missing icon: %s\n' "$icon" >&2
        exit 1
    fi
done

mkdir -p -- "$data_dir/applications"
desktop_tmp=$(mktemp "$data_dir/applications/.datac-desktop.XXXXXX")
binary_tmp=
trap 'rm -f -- "$desktop_tmp"; if [ -n "$binary_tmp" ]; then rm -f -- "$binary_tmp"; fi' EXIT
trap 'exit 1' HUP INT TERM

if [ "${1:-}" != --source ]; then
    mkdir -p -- "$app_dir"
    binary_tmp=$(mktemp "$app_dir/.datac.XXXXXX")
    install -m 755 -- "$executable" "$binary_tmp"
    mv -fT -- "$binary_tmp" "$launcher"
fi
install -D -m 644 -- "$svg" "$data_dir/icons/hicolor/scalable/apps/$app_id.svg"
install -D -m 644 -- "$png" "$data_dir/icons/hicolor/48x48/apps/$app_id.png"

cat > "$desktop_tmp" <<DESKTOP_ENTRY
[Desktop Entry]
Type=Application
Name=DATAC
Comment=Configure instruments and record measurements
Exec=$exec_line
Path=$(printf '%s' "$work_dir" | sed 's/\\/\\\\/g')
Icon=$app_id
Terminal=false
Categories=Science;
DESKTOP_ENTRY
chmod 644 -- "$desktop_tmp"
mv -fT -- "$desktop_tmp" "$desktop_file"

printf '%s\n' 'DATAC is installed. Search for DATAC in your application menu.'
