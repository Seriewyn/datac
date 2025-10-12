import os, sys

import asyncio
from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

import serial
import configparser as cpars
import readline

from datetime import datetime
import csv

def reset_var():
    global var
    var = { 'port': None,
            'baud': None,
            'tsleep': None,
            'tmax': None,
            'output': None,
            'usedChannels': None,
            'channels': None
            }

def parse_input (user_input: str) -> str | list:
    """
    Parse the input from a prompt into the main command and the args.

    Args:
        user_input (str): text from prompt
    Returns:
        cmd (str): main command
        args (list of str): arguments of the commands
    """

    parts = user_input.split()
    if not parts:
        cmd = ''
        args = []
    else:
        cmd = parts[0]
        args = parts[1:]
    return cmd, args

def test_connection(port:str, baud:int) -> None:
    """Test the connection to the device connected through `port`.

    Args:
        port (str): Port (Linux: '/dev/ttyUSB0' or '/dev/ttyS0'
            ; Windows: 'COM1')
        baud (int): Baud number (ex: 9600, 115600)
    """

    try:
        ser = serial.Serial(port, baud, timeout=1) # Open serial port
        try:
            # Try communication
            ser.write(b'*IDN?\n')
            response = ser.readline().decode('ascii').strip()
            print("Connected to:", response)
        except serial.SerialException as e:
            print("Error communicating with device:", e)
            reser_var()
        finally:
            ser.close()  # Ensure the serial port is closed

    except serial.SerialException as e:
        print("Error initializing communication with device:", e)
        reset_var()

def load(file: str, section: str = 'Default') -> None:
    """ Load a configuraton file.

    Load the section `section` of a text file named `file` with the
    configparser library. `file` must contains at least a section with
    multiple fields as `port`, `baud` (see the dictionnary `var` for a
    full list).

    Args:
        file (str): Path to an existing file
        section (str): Section of the file (ex: Default)
    """

    # Verify file existence
    try:
        with open(file) as fp:
            config = cpars.RawConfigParser()
            config.read_file(fp)
    except FileNotFoundError:
        print(f"Loading failed. File {file} does not exist.")
        return
    except cpars.Error as e:
        print(f"Loading failed. Error reading file", e)
        return

    # Reset the dictionnary `var`
    reset_var()

    # Verify section existence and import the config into `var`
    for v in var:
        try:
            var[v] = config.get(section, v)
        except:
            print(f"Loading failed. File {file} has no entry {v} in section {section}.")
            return

    # Correct the types of the dictionnary
    var['baud'] = int(var['baud'])
    var['tsleep'] = int(var['tsleep'])
    var['tmax'] = int(var['tmax'])
    var['usedChannels'] = var['usedChannels'].split(';')
    var['channels'] = var['channels'].split('\n')
    if len(var['channels']): # Channel not empty
        var['channels'] = [c.split(';') for c in var['channels']]

    # Test connection
    test_connection(var['port'], var['baud'])


#def getConfigCSV(filePath: str):
#    arr = []
#    with open(filePath, mode='r') as f:
#        reader = csv.DictReader(f, delimiter=';')
#        for row in reader:
#            arr.append(row)
#    return arr

async def read_data(fp,
                    channels: list,
                    tsleep: float,
                    tmax: float,
                    ser) -> None:
    """
    Read the output from the acquisition station.

    Args:
        fp (file): Output file
        tsleep (float): Interval time between two acquisitions
        tmax (float): Maximum timesession.prompt_async
        ser (serial.serialposix.Serial): Serial port
    """

    t: float = 0.
    while t < tmax:
        # Configure the channels
        for channel in channels:
            # Exemple: b'CONF:TEMP TC,K,(@203)\n'
            config = f"CONF:{channel[2]},(@{channel[0]})\n"
            ser.write(config.encode())

        # Initiate a scan and read data
        ser.write(b'INIT\n')
        ser.write(b'FETC?\n')
        data = ser.readline().decode('ascii').strip()

        dt = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
        fp.write(f"{dt};" + data + '\n')
        t += tsleep
        await asyncio.sleep(tsleep)

async def start(fp) -> None:
    """Start data acquisition from the station.

    Args:
        fp (file): output file
    """

    # Check output variable existence
    if var['output'] is None:
        print("Please load a configuration file using `load <file>`.")
        return

    # Copy only the used channels
    channels = []
    for channel in var['channels']:
        for usedChannel in var['usedChannels']:
            if channel[0] == usedChannel:
                channels.append(channel)


    # Write headline in fp
    headline = ['$t$']
    for channel in channels:
        if channel[1] == '':
            headline.append(channel[0])
        else:
            headline.append(channel[1])
    try:
        fp.write(';'.join(headline)+'\n')
        fp.flush()
    except:
        print(f"Error during writing operation in {var['output']}.")
        return

    try:
        # Open serial port
        ser = serial.Serial(var['port'], var['baud'], timeout=1)
        read_data(fp, channels, var['tsleep'], var['tmax'], ser)

    except serial.SerialException as e:
        print("Error communicating with device:", e)
    finally:
        ser.close()  # Close the serial port
        fp.close()

def stop(message: bool = True) -> None:
    """Stop the data acquisition from the station.

    Args:
        message (bool): Suppress error message
    """

    global current_task
    global fp
    try:
        current_task.cancel()
        current_task = None
        fp.close()
    except Exception:
        if message:
            print("Acquisition is not running.")
        return

def delout() -> None:
    """Delete output file defined in the configuration file.
    """

    # Check output file existence
    try:
        os.remove(var['output'])
    except FileNotFoundError:
        print(f"File {var['output']} does not exist.")
        return
    except TypeError:
        print("Output file path is not defined. Please ̀load` a configuration file.")
        return

def print_val(args: str):
    """Print the value of variables from the dictionnary `var`.

    Args:
        args (str}: List of variables name (ex: "output tsleep tmax")
    """

    for arg in args:
        if arg not in var:
            print(f"{arg}: Unknown variable.")
        else:
            print(f"{arg}: {var[arg]}")

    

async def launch_console() -> None:
    """Launch the interactive console mode.
    """

    print(""",------.       ,--.
|  .---',--.--.`--' ,---.  ,---.
|  `--, |  .--',--.(  .-' | .-. :
|  |`   |  |   |  |.-'  `)\   --.
`--'    `--'   `--'`----'  `----'

FRISE of the INRAE meets Agilent 34970A.
Please enter a command. To get help, enter `help`.
    """)

    reset_var()
    global current_task
    current_task = None
    global fp

    session = PromptSession()

    while True:
        with patch_stdout():
            user_input = await session.prompt_async('>>> ')

        # Parse the input
        cmd, args = parse_input(user_input)
        if not cmd:
            continue

        # Action based on commands
        if cmd == 'delout':
            delout()

        elif cmd == 'exit':
            stop(False)
            break

        elif cmd == 'help':
            print("""List of commands:
delout                  delete the outout file
exit                    exit the command prompt
help                    get the list of commands
load <file> <section>   load a configuration file
print <args>            print variable defined in the configuration file
start                   start acquisition
stop                    stop acquisition""")

        elif cmd == 'load':
            if len(args) == 0:
                print("Syntax `load <file> (<section>)`.")
            elif len(args) == 1:
                load(args[0], 'Default')
            else:
                load(args[0], args[1])

        elif cmd == 'print':
            print_val(args)

        elif cmd == 'start':
            if current_task is None or current_task.done():
                try:
                    # Open output file
                    global fp
                    fp = open(var['output'], 'a')
                except FileNotFoundError:
                    fp = open(var['output'], 'w')
                    print("Creating a new output file `{var['output']`.")
                else:
                    with patch_stdout():
                        user_input = session.prompt(f"File {var['output']} already exists. Do you want to append data at the file end? [y/n]")
                    if user_input.lower != 'y':
                        print("You may want to delete the file manually or with the `delout` command.")
                        return
                current_task = asyncio.create_task(start(fp))
            else:
                print("Acquisition is already running. Use `stop` command to stop it early.")

        elif cmd == 'stop':
            stop(True)

        else:
            print(f"Unknown command: {cmd}. Type `help` to obtain a list of commands.")

def main():
    # Launch api
    asyncio.run(launch_console())


if __name__ == "__main__":
    main()
