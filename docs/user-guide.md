# DATAC user guide

DATAC records measurements from selected instrument channels, displays the latest readings, and plots them as they arrive. If you have not installed it yet, see the [installation instructions](../README.md#installation).

## 1. Connect an instrument in Device Setup

1. Connect the instrument to your computer or network. The **34970A** uses RS-232 or GPIB. The **34972A** and **DAQ970A** use USB or LAN.
2. Open **Device Setup** and click **Detect**.
3. Highlight the instrument in **Available devices**, then click **Select**. Its channels appear in **Sensors**. Repeat this step to add another instrument.

For an RS-232 connection, the settings in DATAC must match the instrument’s front panel. Click **Check settings** after adjusting them. When DATAC offers **Use detected settings**, selecting it copies the detected values into **Device Setup**. USB and LAN instruments have no serial settings to enter.

## 2. Configure channels in Sensors

Each selected instrument has a collapsible section. You can replace its default alias, such as **Agi. 1**, by typing a name in the field beside the disclosure arrow.

| Field | What it controls |
| --- | --- |
| **Scan** | Includes the channel in the next acquisition. |
| **Name** | Gives the channel a label for the acquisition table, graph and saved data. |
| **Function** and **Range** | Select the measurement and its range or sensor type. The choices depend on the instrument, module and channel. For example, select **Thermocouple** and **Type K** for a type K probe. |
| **Unit** | Adds a label such as `°C` or `Pa`. The label alone does not convert the reading. |
| **Scale**, **a**, **b**, **c** | Applies the conversion **a × x² + b × x + c** to each raw reading **x**. For a linear conversion, use **a = 0**, **b** as the gain and **c** as the offset. |

Press **Enter** on an editable cell to start editing or open its drop-down. For a 4-wire measurement, leave **Scan** unchecked on the paired sense channel. The instrument reserves that channel for the measurement.

## 3. Record an acquisition

Before starting, open **Settings** to choose the **Output folder**, **Filename template** and **File format**. The preview shows the resolved filename. For example, `%A%M%d-%h-%m-%s_data` can produce `20261202-16-21-32_data.csv`.

In **Scan and Data**, choose when to start and stop and how often to take a reading.

| Control | Choices |
| --- | --- |
| **Start** | **Immediately**, or **Manual** with a delay and unit. |
| **End** | **Never**, or **Manual** with an acquisition duration and unit. |
| **Scan interval** | **Fastest**, or **Manual** with an interval and unit. |

Press **▶** to start. The table fills with the checked channels and shows the latest value for each. Press **Pause** to suspend the run and **▶** to resume it. Press **■** to end the run. Stop the acquisition before changing instrument or channel settings.

DATAC writes CSV readings as they arrive. With XLSX selected, it writes to a temporary CSV journal during the run and creates the workbook when the acquisition ends.

## 4. Plot and export measurements

Open **Graph** to see the series for the scanned channels. Use **Show** to hide or restore a curve, and change its **Color**, **Marker** or **Linestyle** in the table. Hover over the plot to read the nearest visible measurement. The controls below the plot set the grid, time unit, background and graph language. **Language → Auto** follows the interface language.

**Scale** in the graph rescales each curve by a power of ten for display. The factor appears in the table and legend. This is separate from the sensor conversion in **Sensors**. A channel name such as `$$\alpha_2$$` displays as formatted math in the graph, its legend and the channel-name columns.

- **Save image** exports the plot as PNG, JPG, PDF or SVG.
- **Export Python code** creates a standalone pandas and Matplotlib script. Save the acquisition first so the script can find its data. Run the script with Python to display the plot, add `--save` to choose an image file, or supply an output path. Use `--input` to plot another DATAC acquisition.

```sh
python plot_code.py
python plot_code.py --save plot.pdf
python plot_code.py --input another_acquisition.csv
```

Running the exported script requires pandas and Matplotlib. XLSX input also requires openpyxl, and the script’s file dialogs use PySide6.

## 5. Save or reopen an acquisition

- **File → Save acquisition file** saves the current instrument and sensor configuration. You can save it before starting a scan. Existing measurements are included when the configuration of the scanned channels still matches. DATAC tells you when it saves the configuration alone.
- **File → Load acquisition file** reopens a DATAC CSV or XLSX file. If it contains measurements, DATAC restores them in **Scan and Data** and **Graph**. DATAC also checks which saved instruments are available for a new run.

## If an instrument is unavailable

- Check the cable or network connection, then click **Detect** again. For USB or GPIB, check the [driver and permission requirements](../README.md#instrument-connection-requirements).
- For RS-232, check the front-panel settings and use **Check settings** in **Device Setup**.
- If a loaded configuration includes an instrument you will not use for this run, clear **Scan** on its channels or deselect it.
