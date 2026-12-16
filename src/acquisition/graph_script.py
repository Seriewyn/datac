"""Generate a standalone pandas and Matplotlib reproduction of the DATAC plot."""

import os
from pathlib import Path
from pprint import pformat

from acquisition.configuration import ALARM_STATUS_MARKER, DATA_SECONDS_PER_UNIT, save_text_atomically
from acquisition.files import CHANNEL_DATE_MARKER


def write_graph_script(path, recordings, options, *, timeline_start=None):
    """Generate a standalone plot script with portable paths to its measurement files."""
    data_files = []
    for recording in recordings:
        try:
            data_file = os.path.relpath(recording.source, path.parent)
        except ValueError:
            # Windows paths on different drives cannot be made relative.
            data_file = str(recording.source)
        data_files.append((data_file, recording.source_rows, recording.columns))
    settings = {
        "ALARM_STATUS_MARKER": ALARM_STATUS_MARKER,
        "CHANNEL_DATE_MARKER": CHANNEL_DATE_MARKER,
        "DATA_SECONDS_PER_UNIT": DATA_SECONDS_PER_UNIT,
        "DATA_FILES": data_files,
        "TIMELINE_START": timeline_start.isoformat() if timeline_start is not None else None,
        **options,
    }
    constants = "\n".join(f"{key} = {pformat(value, sort_dicts=False)}" for key, value in settings.items())
    template = Path(__file__).with_name("plot_template.py").read_text(encoding="utf-8")
    source = template.replace("# DATAC_ACQUISITION_SETTINGS", constants, 1)
    save_text_atomically(path, source)
