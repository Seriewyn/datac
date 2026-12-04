<p align="center">
  <img src="src/resources/logo.svg" alt="DATAC logo" width="112">
</p>

<h1 align="center">DATAC</h1>

DATAC stands for **Data Acquisition**. It is a desktop application for configuring laboratory instruments, recording measurements, and plotting them live. It saves acquisitions as CSV or XLSX and exports figures or standalone Python scripts for reproducing plots.

| Supported instrument | Connection |
| --- | --- |
| Agilent / HP 34970A | RS-232 or GPIB |
| Keysight 34972A | USB or LAN |
| Keysight DAQ970A | USB or LAN |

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

- [Install the prebuilt release on Linux](#install-the-prebuilt-release-linux) to get DATAC in your application menu without installing Python.
- [Run the prebuilt Windows executable](#run-the-prebuilt-executable-windows) to launch DATAC without installing Python.
- [Install DATAC on Windows](#install-datac-on-windows) to add a Start menu shortcut and a Windows uninstall entry.
- [Set up and run from source](#set-up-and-run-from-source) on Windows, macOS or Linux.

### Install the prebuilt release (Linux)

Extract the standalone archive for your CPU architecture, open a terminal in the extracted folder, and run:

```sh
sh install.sh
```

Search for **DATAC** in your application menu. Installation is per user and requires no administrator privileges. To update, extract the new release and run its installer. Check the [instrument connection requirements](#instrument-connection-requirements) for your hardware.

### Run the prebuilt executable (Windows)

Double-click the portable `DATAC.exe` in File Explorer. It includes Python and DATAC's Python dependencies and can run from a folder of your choice. See [Build the portable executable](#build-the-portable-executable) to create it locally.

### Install DATAC on Windows

Run `DATAC-Setup-<version>-windows-x86_64.exe` and follow the installer. Launch **DATAC** from the Start menu. To uninstall, find **DATAC** under **Settings → Apps → Installed apps**. See [Create the Windows installer with Inno Setup](#create-the-windows-installer-with-inno-setup) to build the installer locally.

Both Windows options may require separate instrument drivers. Check the [instrument connection requirements](#instrument-connection-requirements) for your hardware.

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

#### Add the Linux source checkout to the application menu

From the repository root, after setting up the Python environment, run:

```sh
sh install.sh --source
```

This creates the same **DATAC** menu entry as the prebuilt installer. If you move the checkout, rerun the installer from its new location.

### Uninstall from the Linux application menu

Run this command from the extracted release folder or the source checkout:

```sh
sh uninstall.sh
```

It removes the menu entry, installed icons and standalone executable. Preferences, acquisition files and the source checkout are kept.

### Instrument connection requirements

Install **Keysight IO Libraries Suite** before using DATAC to control a **DAQ970A** or **34972A** over USB or LAN. [Download Keysight IO Libraries Suite](https://www.keysight.com/fr/en/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637.html)

USB instruments used with the Python VISA backend need a compatible USB driver library, such as libusb. The operating system must also grant your account access to the device. GPIB connections require a driver for your GPIB adapter. For LAN connections, make sure the instrument and computer can reach each other over the network. [PyVISA-py installation and interface requirements](https://pyvisa.readthedocs.io/projects/pyvisa-py/en/stable/installation.html)

On Debian or Ubuntu, install the `python3-venv` package if Python cannot create the virtual environment. For RS-232 access on these distributions, add your account to the `dialout` group, then sign out and back in.

```sh
sudo usermod -aG dialout "$USER"
```

## Advanced: build a standalone release

### Linux

Complete the [Linux source setup](#set-up-and-run-from-source), then run these commands from the repository root. Build on a Linux system with the same CPU architecture as the target and a glibc version no newer than the oldest system you want to support. [PyInstaller Linux compatibility](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps-forward-compatible)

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
tar -czf datac-v1.0-linux-x86_64.tar.gz -C dist \
  datac datac.svg datac-48.png install.sh uninstall.sh
```

### Windows

#### Build the portable executable

Complete the [Windows source setup](#set-up-and-run-from-source) on Windows with x86-64 Python. Confirm the virtual environment uses that architecture, then build with PyInstaller from the repository root. [PyInstaller options](https://pyinstaller.org/en/stable/usage.html)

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

Install [Inno Setup](https://jrsoftware.org/isinfo.php) 6.3 or later and build `dist\DATAC.exe` first. Save the script below as `DATAC.iss` at the repository root, next to `README.md`. Update `AppVersion` and `OutputBaseFilename` for each version and keep `AppId` stable so the installer can recognize earlier installations made with this script. [Inno Setup configuration reference](https://jrsoftware.org/inno-setup/documentation/topic_setupsection.htm)

```ini
[Setup]
AppId=DATAC
AppName=DATAC
AppVersion=1.0
DefaultDirName={localappdata}\Programs\DATAC
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=src\resources\datac.ico
UninstallDisplayIcon={app}\DATAC.exe
OutputDir=dist
OutputBaseFilename=DATAC-Setup-1.0-windows-x86_64
WizardStyle=modern

[Files]
Source: "dist\DATAC.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\DATAC"; Filename: "{app}\DATAC.exe"; WorkingDir: "{app}"
```

Open `DATAC.iss` in the Inno Setup Compiler and choose **Build → Compile**. If the compiler is on your PowerShell `PATH`, you can also run `ISCC.exe .\DATAC.iss` from the repository root. The resulting `dist\DATAC-Setup-1.0-windows-x86_64.exe` installs DATAC for the current user without requesting administrator privileges. [Inno Setup installation privileges](https://jrsoftware.org/inno-setup/documentation/topic_setup_privilegesrequired.htm)

Test the installer with a standard Windows account. Launch DATAC from the Start menu, check that it appears under **Settings → Apps → Installed apps**, and verify that uninstalling removes the program and shortcut.

## User guide

See the [DATAC user guide](docs/user-guide.md) for instrument setup, recording, and graph exports.

## Contributors

- Damien THOMAS
- Elyamine DAHMANA
