<p align="center">
  <img src="src/resources/logo.svg" alt="DATAC logo" width="112">
</p>

<h1 align="center">DATAC</h1>

<p align="center">English | <a href="README.fr.md">Français</a></p>

DATAC stands for **Data Acquisition**. It is a desktop application for configuring laboratory instruments, recording measurements, and plotting them live. It saves acquisitions as CSV or XLSX and exports figures or standalone Python scripts for reproducing plots.

| Instrument | Connection | Windows and Linux driver | DATAC on macOS |
| --- | --- | --- | --- |
| Agilent / HP 34970A | RS-232 or GPIB | Serial driver or compatible GPIB driver | RS-232 with a compatible adapter can be tried. GPIB is unverified. |
| Keysight 34972A | USB or LAN | Keysight IO Libraries Suite for the standard setup | Keysight setup unavailable. PyVISA-py over LAN or USB is unverified. |
| Keysight DAQ970A | USB or LAN | Keysight IO Libraries Suite for the standard setup | Keysight setup unavailable. PyVISA-py over LAN or USB is unverified. |

If your instrument is missing from this list, [open an issue](https://github.com/Seriewyn/datac/issues/new) to request support.

## Screenshots

<table>
  <tr>
    <td align="center">
      <a href="docs/imgs/device_setup.png"><img src="docs/imgs/device_setup.png" alt="Device Setup tab" width="210"></a><br>
      <strong>Device Setup</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/sensors.png"><img src="docs/imgs/sensors.png" alt="Sensors tab" width="210"></a><br>
      <strong>Sensors</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/scan_and_data.png"><img src="docs/imgs/scan_and_data.png" alt="Scan and Data tab" width="210"></a><br>
      <strong>Scan and Data</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/graph.png"><img src="docs/imgs/graph.png" alt="Graph tab" width="210"></a><br>
      <strong>Graph</strong>
    </td>
  </tr>
</table>

## Installation

Use a prebuilt release on Linux or Windows, install DATAC in the Windows Start menu, or run it from source on any of the three platforms.

- [Install the prebuilt release on Linux](#install-the-prebuilt-release-linux) to get DATAC in your application menu without installing Python.
- [Run the prebuilt Windows executable](#run-the-prebuilt-executable-windows) to launch DATAC without installing Python.
- [Install DATAC on Windows](#install-datac-on-windows) to add a Start menu shortcut and a Windows uninstall entry.
- [Set up and run from source](#set-up-and-run-from-source) on Windows, macOS or Linux.

### Install the prebuilt release (Linux)

Extract the standalone archive for your CPU architecture, open a terminal in the extracted folder, and run:

```sh
sh install.sh
```

Search for **DATAC** in your application menu. Installation is per user and requires no administrator privileges. To update, extract the new release and run its installer (see [instrument connection requirements](#instrument-connection-requirements)).

### Run the prebuilt executable (Windows)

Double-click the portable `DATAC.exe` in File Explorer. It includes Python and DATAC's Python dependencies and can run from a folder of your choice (see [how to build the portable executable](#build-the-portable-executable)).

### Install DATAC on Windows

Run `DATAC-Setup-<version>-windows-x86_64.exe` and follow the installer. Launch **DATAC** from the Start menu. To uninstall, find **DATAC** under **Settings → Apps → Installed apps** (see [how to create the Windows installer with Inno Setup](#create-the-windows-installer-with-inno-setup)).

Both Windows options may require separate instrument drivers (see [instrument connection requirements](#instrument-connection-requirements)).

### Set up and run from source

DATAC runs from source in a Python virtual environment. Install **Python 3.10 or later**. If you have Git, clone the repository. If you already have the source files, open a terminal in the folder containing `requirements.txt`.

```sh
git clone https://github.com/Seriewyn/datac.git
cd datac
```

**Windows**

Run these commands in PowerShell from the repository root.

```powershell
py -3 -m venv datac-env
.\datac-env\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS and Linux**

Run these commands in a terminal from the repository root.

```sh
python3 -m venv datac-env
./datac-env/bin/python -m pip install -r requirements.txt
```

#### Launch from a terminal

Start in the repository root each time. Use the Python interpreter in `datac-env` to launch DATAC from the `src` directory.

**Windows (PowerShell)**

```powershell
cd src
..\datac-env\Scripts\python.exe main.py
```

**macOS and Linux**

```sh
. ./datac-env/bin/activate
cd src
python main.py
```

#### Simulate an acquisition instrument

From `src`, run `python main.py --simulate` with the project environment active
to simulate one scanner, or run `python main.py --simulate 3` to simulate three.

In **Device Setup**, click **Detect** and select the simulated 34972A scanners.
In **Sensors**, check **Scan** for the channels you want to measure, then start
the acquisition in **Scan and Data**. The simulator produces varying values
with random noise. DATAC displays and records them using the usual acquisition
settings.

#### Graph hardware acceleration

DATAC uses Qt's OpenGL viewport by default if a hardware renderer is available.
It falls back to CPU rendering otherwise. Image and Python exports keep their
existing rendering paths.

#### Add the Linux source checkout to the application menu

From the repository root, after setting up the Python environment, run:

```sh
sh install.sh --source
```

This creates the same **DATAC** menu entry as the prebuilt installer. If you move the checkout, rerun the installer from its new location.

#### Add the source checkout to the Windows Start menu

After setting up the Python environment, press **Windows + R**, enter `shell:programs`, and create a shortcut named **DATAC** in that folder. Set the following shortcut properties, replacing `C:\path\datac` with the checkout's absolute path.

- **Target** – `"C:\path\datac\datac-env\Scripts\pythonw.exe" "C:\path\datac\src\main.py"`
- **Start in** – `C:\path\datac\src`

Search for **DATAC** in the Start menu. To remove the entry, delete the shortcut from `shell:programs`.

#### Add the source checkout to Applications on macOS

In Automator, create an **Application**, add **Run Shell Script**, and paste the following commands with your checkout's absolute path (see [scripts in Automator](https://support.apple.com/guide/automator/use-scripts-aut4bb6b2b4f/mac)).

```sh
cd "/Users/your-name/datac/src" || exit 1
exec ../datac-env/bin/python main.py
```

Save it as `DATAC.app` in `~/Applications`. Open it from Finder or add it to the Dock. If you move the checkout, update the path in the Windows shortcut or the Automator application.

### Uninstall from the Linux application menu

Run this command from the extracted release folder or the source checkout:

```sh
sh uninstall.sh
```

It removes the menu entry, installed icons and standalone executable. Preferences, acquisition files and the source checkout are kept.

### Instrument connection requirements

Install **Keysight IO Libraries Suite** for the standard **34972A** and **DAQ970A** setup on Windows or Linux. Driver availability also depends on the interface and OS version.

- **Windows x64** – [Download IO Libraries Suite 2026 Update 1](https://www.keysight.com/ch/de/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637/keysight-io-libraries-suite-2026-update-1.html). Select **Download Windows x64 IOLS**.
- **Linux x64** – [Download IO Libraries Suite 2025 for Linux](https://www.keysight.com/us/content/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637/keysight-io-libraries-suite-2025-for-linux.html). Download both the **Prerequisite** and **Main** packages and install them in that order on a supported distribution.
- **Other versions and architectures** – [Keysight download catalog](https://www.keysight.com/zz/en/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637.html).

The Linux release provides a VISA driver for Linux. Keysight provides no macOS release, and the Linux package cannot be installed natively on macOS. On a Mac, you can try **PyVISA-py**, which is included in DATAC's dependencies, preferably over LAN. For USB, also install libusb. Operation with each instrument and interface remains unverified on macOS. **NI-VISA** is another option where your macOS version and interface are supported (see [PyVISA-py requirements](https://pyvisa.readthedocs.io/projects/pyvisa-py/en/stable/installation.html) and [NI-VISA compatibility](https://www.ni.com/en/support/documentation/compatibility/17/ni-visa-features-and-operating-system-compatibility.html)).

For RS-232, use a serial adapter recognized by your OS. GPIB requires a compatible driver for your GPIB adapter. For USB, your account needs access to the instrument. For LAN, check that the computer and instrument can reach one another.

On Debian or Ubuntu, install the `python3-venv` package if Python cannot create the virtual environment. For RS-232 access on these distributions, add your account to the `dialout` group, then sign out and back in.

```sh
sudo usermod -aG dialout "$USER"
```

## Advanced: build a standalone release

### Linux

Complete the [Linux source setup](#set-up-and-run-from-source), then run these commands from the repository root. Build on a Linux system with the same CPU architecture as the target and a glibc version no newer than the oldest system you want to support (see [PyInstaller Linux compatibility](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps-forward-compatible)).

```sh
./datac-env/bin/python -m pip install PyInstaller
./datac-env/bin/python -m PyInstaller --onefile --name datac \
  --collect-submodules pyvisa_py \
  --add-data "src/resources:resources" \
  --add-data "src/acquisition/plot_template.py:acquisition" \
  src/main.py
install -m 644 src/resources/logo.svg dist/datac.svg
install -m 644 src/resources/logo-48.png dist/datac-48.png
install -m 755 install.sh uninstall.sh dist/
```

After testing the executable, archive it with its icons and installer scripts. Adjust the version and architecture in the filename to match the build.

```sh
tar -czf datac-v1.1-linux-x86_64.tar.gz -C dist \
  datac datac.svg datac-48.png install.sh uninstall.sh
```

### Windows

Windows packaging has two stages. **PyInstaller** bundles DATAC, Python, and its dependencies into a portable executable you can run directly. For an installable release, **Inno Setup** uses that executable, copies it into the user's installation folder, creates a Start menu shortcut, and registers an uninstaller. You can stop after the first stage if you only need the portable executable (see [Inno Setup features](https://jrsoftware.org/inno-setup/documentation/topic_whatisinnosetup.htm)).

#### Build the portable executable

Complete the [Windows source setup](#set-up-and-run-from-source) on Windows with x86-64 Python. Confirm the virtual environment uses that architecture, then build with PyInstaller from the repository root (see [PyInstaller options](https://pyinstaller.org/en/stable/usage.html)).

```powershell
.\datac-env\Scripts\python.exe -c "import platform, struct; assert platform.machine().upper() in ('AMD64', 'X86_64') and struct.calcsize('P') == 8, 'Use x86-64 Python'"
.\datac-env\Scripts\python.exe -m pip install PyInstaller

.\datac-env\Scripts\python.exe -m PyInstaller `
  --onefile --windowed --name DATAC `
  --icon "src/resources/datac.ico" `
  --collect-submodules pyvisa_py `
  --add-data "src/resources:resources" `
  --add-data "src/acquisition/plot_template.py:acquisition" `
  src/main.py
```

PyInstaller writes `dist\DATAC.exe`. Copy it outside the repository and run it to check that it works independently of the source tree. Check the icon, connect an instrument, record a short acquisition, and export a Python script. For startup diagnostics, build with `--console` in place of `--windowed` and launch the result from PowerShell.

#### Create the Windows installer with Inno Setup

Install Inno Setup 6.3 or later and build `dist\DATAC.exe` with PyInstaller first. Then use the [DATAC.iss](DATAC.iss) file in the repository root (see [Inno Setup downloads](https://jrsoftware.org/isinfo.php)).

Open `DATAC.iss` in the Inno Setup Compiler and choose **Build → Compile**. If the compiler is on your PowerShell `PATH`, you can also run `ISCC.exe .\DATAC.iss` from the repository root. The resulting `dist\DATAC-Setup-1.1-windows-x86_64.exe` installs DATAC for the current user without requesting administrator privileges (see [Inno Setup installation privileges](https://jrsoftware.org/inno-setup/documentation/topic_setup_privilegesrequired.htm)).

Test the installer with a standard Windows account. Launch DATAC from the Start menu, check that it appears under **Settings → Apps → Installed apps**, and verify that uninstalling removes the program and shortcut.

## User guide

See the [DATAC user guide](docs/user-guide.md) for instrument setup, recording, and graph exports.

## Contributors

- Damien THOMAS
- Elyamine DAHMANA
