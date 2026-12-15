# DATAC user guide

<p align="center">English | <a href="user-guide.fr.md">Français</a></p>

DATAC records measurements from selected instrument channels, displays the latest readings, and plots them as they arrive. If you have not installed it yet, see the [installation instructions](../README.md#installation).

## 1. Connect an instrument in Device Setup

1. Connect the instrument to your computer or network. The **34970A** uses RS-232 or GPIB. The **34972A** and **DAQ970A** use USB or LAN.
2. Open **Device Setup** and click **Detect**.
3. Highlight one or more instruments in **Available devices**, then press **Enter** or click **Select**. Their channels appear in **Sensors**. Use **Shift** to highlight a range or **Ctrl** (**Cmd** on Mac) to pick individual rows. Press **Delete** or **Backspace** to deselect the highlighted instruments.

Drag the divider between the two panels to adjust their height.

For an RS-232 connection, the settings in DATAC must match the instrument’s front panel. Click **Check settings** after adjusting them. When DATAC offers **Use detected settings**, selecting it copies the detected values into **Device Setup**. USB and LAN instruments have no serial settings to enter.

## 2. Configure channels in Sensors

Each selected instrument has a collapsible section. The default name is the instrument’s serial number, or its VISA address if the serial number is unavailable. Use the field beside the disclosure arrow to choose a unique name.

| Field | What it controls |
| --- | --- |
| **Scan** | Includes the channel in the next acquisition. |
| **Name** | Gives the channel a label for the acquisition table, graph and saved data. |
| **Function** and **Range** | Select the measurement and its range or sensor type. **Thermocouple** defaults to **Type T**. Select the probe type in **Range** if you use a different probe. |
| **Unit** | Adds a label such as `°C` or `Pa`. The label alone does not convert the reading. |
| **Scale**, **a**, **b**, **c** | Applies the conversion **a + b × x + c × x²** to each raw reading **x**. For a linear conversion, use **c = 0**, **b** as the gain and **a** as the offset. |
| **Custom formula** | Click **Undefined** to define a scaling function using the raw reading `x`. **Save** enables scaling and displays the return expression. **Scale** controls whether the formula is applied during acquisition. Select the formula cell and press Delete or Backspace, or choose **Don't use** in the editor, to restore access to the polynomial coefficients. |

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

Each instrument appears in the table before the scan begins. Use the **Play/Pause** and **Stop** buttons in the **Ctrl** column to control it independently. The top-level controls start and control a global acquisition. During a global or individual acquisition, only the controls used to start it are available.

With several instruments selected, DATAC writes one file per instrument. Each file contains that instrument’s configuration and measurements. In **Settings**, the default folder template is `%A%M%d-%h-%m-%s_acquisition` and the default filename template is `%c_data`. The `%c` code inserts the instrument name and DATAC adds the selected format’s extension.

DATAC writes CSV readings as they arrive, with a semicolon between fields, elapsed time in seconds, and a decimal point. Acquisition files use the device header with the `Serial number` column. With XLSX selected, it writes to a temporary CSV journal during the run and creates the workbook when the acquisition ends.

When you click **Play**, DATAC can resume the last acquisition it ran if it contains usable files for all instruments about to scan and the settings still match. Choose **No** in the confirmation to start new files.

To append measurements to files you have opened, choose **File → Continue in loaded files**, then select one instrument or **All loaded instruments**.

### Configure channel alarms

1. Open **Settings**, check **Enable alarms**, and click **Apply**.
2. In **Sensors**, check **Scan** for the channel you want to monitor. Under **Alarm**, enter a **Minimum**, a **Maximum**, or both. Leave a field blank to omit that threshold.
3. Select any combination of **Beep**, **Email** and **Stop** for the channel. To use **Email**, first configure and test an address in **Settings**.
4. Start the acquisition in **Scan and Data**. The **Alarm** column shows active violations, and the most recent alarm remains visible after readings return within limits. **Stop** saves the scan that triggered the alarm before ending the acquisition.

Enter limits in the channel's displayed units after scaling, including any custom formula. For example, if a voltage channel is scaled to pressure in kPa, a **Maximum** of `250` triggers when the scaled reading exceeds 250 kPa. The time plot marks out-of-range points and line segments in red with a dark red outline. Toggle this display with **Graph → Options → General → Show alarm markers**.

To include alarm states in CSV and XLSX, enable **Settings → Include alarms in exports**. DATAC adds an **Alarm** column after each measurement channel with codes `0` for no alarm, `1` below the minimum, and `2` above the maximum. Thresholds and actions are saved with the channel configuration. Loading a file with alarms restores the applicable settings and displays past alarm states.

### Set up email alerts with Gmail

DATAC sends through an existing SMTP server. With Gmail, you use Google's server directly over the internet and can leave your router and DNS settings as they are.

1. In the Google account that will send the alerts, enable **2-Step Verification** and create an app password for DATAC. If the app-password option is unavailable on a work or school account, ask your administrator which SMTP relay you can use. [Google's app password instructions](https://support.google.com/accounts/answer/185833?hl=en)
2. In DATAC, open **Settings**, enable alarms, and enter the recipient under **Email address**. For a first test, you can use the same Gmail address as both sender and recipient.
3. Open **Advanced options** and enter the following settings. For a Gmail address, the **Test** button can also fill in the server, port and username automatically. [Gmail SMTP settings](https://support.google.com/mail/thread/216010312/how-to-set-up-my-personal-account-to-email-from-an-epson-printer?hl=en)

   | DATAC setting | Example |
   | --- | --- |
   | **Email address** | `your.name@gmail.com` or another recipient |
   | **SMTP server** | `smtp.gmail.com` |
   | **SMTP port** | `465` (TLS from the start of the connection) |
   | **SMTP sender** | `your.name@gmail.com` |
   | **SMTP username** | Your full sending Gmail address, such as `your.name@gmail.com` |
   | **SMTP password (session only)** | The app password you generated for DATAC |

4. Click **Test** and check the recipient's inbox, including the spam folder. Once the test message arrives, click **Apply**, then enable **Email** for the relevant channels in **Sensors → Alarm**.
5. To verify an actual alarm, use a short test acquisition with a threshold you expect the reading to cross. Check that the violation appears in **Scan and Data** and that the alert arrives in your inbox.

The password entered in DATAC is kept in memory until you quit. Re-enter it after restarting, or supply `DATAC_SMTP_PASSWORD` in the process environment for unattended launches. By default, DATAC waits at least **30 minutes between automatic emails** across all channels during the current app session. Change this under **Advanced options → Minimum time between emails**. **Test** sends a message on demand.

For an institutional relay, enter the SMTP server, port, sender and any credentials supplied by your administrator. DATAC uses implicit TLS on port 465 and STARTTLS on other ports.

## 4. Plot and export measurements

Open **Graph** to see the series for the scanned channels. Use **Show** to hide or restore a curve, and change its **Color**, **Marker** or **Linestyle** in the table. Hover over the plot to read the nearest visible measurement. Open **Options** from the toolbar gear or right-click the plot background to access the same graph settings. In **Grid**, choose the X and Y grid lines and their opacity. **Language → Auto** follows the interface language.

Select multiple cells in **Marker** or **Linestyle** to apply a dropdown choice to all selected cells in that column. These columns support CSV copy and paste. Delete or Backspace restores the default circle marker or solid line.

Under **Graph → Options → General → Time window**, choose **Manual** and a duration. The axis has room for incoming measurements and shifts by the selected duration when they reach its right edge. Pan or zoom to inspect earlier measurements. **Reset plot view** resumes automatic following.

On the time plot, DATAC adjusts the displayed detail to the view. The overview keeps the minima and maxima of groups of points. Zoom in to see individual readings. During acquisition, automatic axes grow in steps. DATAC records every measurement.

The on-screen graph uses hardware-accelerated OpenGL when available and falls back to CPU rendering.

The toolbar above the plot groups **Reset plot view**, **Expand graph**, **Zoom** and **Curve highlighting**. Enable zoom and drag across the plot to set both axis limits. Press Esc during the drag to cancel the selection. Turn on **Curve highlighting** to highlight a curve and its legend entry when you hover over either. Right-click either to **Isolate curve** or **Show all curves**. The plot's context menu also offers **Show all curves**.

Under **Graph Y scale**, **Normalized** displays each curve divided by a power of ten, and **Raw values** displays the measured values. **Reference** shows ten vertical divisions around a fixed center line. **Reference Y** sets each curve’s value at the center, and **Scale Y** sets its units per division. Drag a curve vertically with the zoom tool off to change its reference. **Reset plot view** fits each curve’s reference and scale to its data. A channel name such as `$$\alpha_2$$` displays as formatted math in the graph, its legend and the channel-name columns.

Use **Aspect ratio** to set the width-to-height ratio of the plot area in DATAC and in image and Python exports. **Auto** fills the available space. Axis labels and the legend sit outside the plot area.

DATAC draws representative samples when the graph is dense, retaining extrema and data gaps. Zoom in to inspect the individual measurements. This display optimization leaves the acquisition file and exports intact.

In the graph context menu, **Average** calculates a point-by-point average of the visible curves. The average updates when you change which curves are shown or when new measurements arrive.

The image and Python export dialogs open in the acquisition folder by default.

- **Save image** exports the plot as PNG, JPG, PDF or SVG.
- **Export code** creates a standalone pandas and Matplotlib script. Save the acquisition first so the script can find its data. Run the script with Python to display the plot, add `--save` to choose an image file, or supply an output path. Use `--input` to plot another DATAC acquisition.

```sh
python plot_code.py
python plot_code.py --save plot.pdf
python plot_code.py --input another_acquisition.csv
```

Running the exported script requires pandas and Matplotlib. XLSX input also requires openpyxl, and the script’s file dialogs use PySide6.

## 5. Save or reopen an acquisition

- **File → Save acquisition file** saves the current instrument and sensor configuration. You can save it before starting a scan. Existing measurements are included when the configuration of the scanned channels still matches. DATAC tells you when it saves the configuration alone.
- **File → Load acquisition file** reopens one or more DATAC CSV or XLSX files. Select multiple files together to restore several instruments. If it contains measurements, DATAC restores them in **Scan and Data** and **Graph**. DATAC also checks which saved instruments are available for a new run.

## Simulate an acquisition

Follow the steps to launch DATAC from a terminal and add `--simulate` to the launch command. Use `--simulate 3` to simulate three scanners. [Launch from a terminal](../README.md#launch-from-a-terminal)

In **Device Setup**, click **Detect** and select the simulated 34972A scanners. In **Sensors**, check **Scan** for the channels you want to measure, then start the acquisition in **Scan and Data**. DATAC displays and records the simulated measurements using the usual acquisition settings.

## If an instrument is unavailable

- Check the cable or network connection, then click **Detect** again. For USB or GPIB, check the [driver and permission requirements](../README.md#instrument-connection-requirements).
- For RS-232, check the front-panel settings and use **Check settings** in **Device Setup**.
- If a loaded configuration includes an instrument you will not use for this run, clear **Scan** on its channels or deselect it.
