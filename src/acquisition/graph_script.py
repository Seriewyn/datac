"""Generate a standalone pandas and Matplotlib reproduction of the DATAC plot."""

import os
from pathlib import Path
from pprint import pformat

from acquisition.configuration import ALARM_STATUS_MARKER, DATA_SECONDS_PER_UNIT, save_text_atomically


def write_graph_script(path, acquisition, options):
    """Generate and atomically save a standalone plot script with a portable data path."""
    try:
        data_file = os.path.relpath(acquisition.source, path.parent)
    except ValueError:
        # Windows paths on different drives cannot be made relative.
        data_file = str(acquisition.source)
    settings = {
        "ALARM_STATUS_MARKER": ALARM_STATUS_MARKER,
        "DATA_SECONDS_PER_UNIT": DATA_SECONDS_PER_UNIT,
        "ORIGINAL_CHANNELS": tuple(acquisition.columns),
        "ROW_COUNT": len(acquisition.samples),
        **options,
    }
    constants = f"DATA_FILE = Path(__file__).resolve().parent / {data_file!r}\n"
    constants += "\n".join(f"{key} = {pformat(value, sort_dicts=False)}" for key, value in settings.items())
    template = Path(__file__).with_name("plot_template.py").read_text(encoding="utf-8")
    source = template.replace("# DATAC_ACQUISITION_SETTINGS", constants, 1)
    save_text_atomically(path, source)
