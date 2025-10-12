import os, sys
import serial
import configparser as cpars
import csv
import asyncio

import readline
import shlex

def reset_var ():
    global var
    var = { 'port': None,
            'baud': None,
            'tsleep': None,
            'tmax': None,
            'output': None,
            'graphicMode': None,
            'usedChannels': None,
            'channels': None
            }

def load (file: str):
    # Verify file existence
    if not os.path.exists (file):
        print (f"File {file} does not exist.")

    # Get the file
    config = cpars.RawConfigParser()
    config.read(file)
    
    # Read the useful values
    reset_var()

    var['port'] = config.get ("Central configuration", "port")
    var['baud'] = int(config.get ("Central configuration", "baud"))
    var['tsleep'] = int(config.get ("Central configuration", "tsleep"))
    var['tmax'] = int(config.get ("Central configuration", "tmax"))
    var['output'] = config.get ("Central configuration", "output")
    var['graphicMode'] = bool(config.get ("Central configuration", "graphicMode"))
    var['usedChannels'] = config.get ("Channels configuration", "usedChannels").split(';')
    var['channels'] = config.get ("Channels configuration", "channels").split('\n')
    if len(var['channels']): # Channel not empty
        var['channels'] = [c.split(';') for c in var['channels']]

def getConfigCSV (filePath: str):
    arr = []
    with open(filePath, mode='r') as f:
        reader = csv.DictReader(f, delimiter=';')
        for row in reader:
            arr.append(row)
    return arr

async def read_data(tsleep: int,
                    tmax: int,
                    ser: serial.serialposix.Serial,
                    fp):
    t = 0
    while t < var['tmax']:
        # Configure the channels
        for var['channel'] in var['channels']:
            for var['usedChannel'] in var['usedChannels']:
                if var['channel'][0] == var['usedChannel']:
                    # Exemple: b'CONF:TEMP TC,K,(@203)\n'
                    config = f"CONF:{var['channel'][1]},(@{var['channel'][0]})\n"
                    ser.write(config.encode()) 

        # Initiate a scan and read data
        ser.write(b'INIT\n')
        ser.write(b'FETC?\n')
        data = ser.readline().decode('ascii').strip()

        fp.write (data + '\n')
        t += var['tsleep']
        await asyncio.sleep(var['tsleep'])

def sendCommand ():
    # Check output variable existence
    if var['output'] is None:
        print("Please load a configuration file using: `load <file>`.")
    # Check output file existence
    elif os.path.exists (output):
        print (f"File {output} already exists. Delete it manually or with `delout` command")
    # Open output file
    else:
        with open (output, 'w') as fp:
            print(type(fp))
            try:
                # Open serial port
                ser = serial.Serial(port, baud, timeout=1)
                if ser.is_open:
                    # Write a command to the instrument (example: ID query)
                    ser.write(b'*IDN?\n')
                    response = ser.readline().decode('ascii').strip()
                    print("Connected to:", response)
            
                    asyncio.run (read_data (tsleep, tmax, ser, fp))

            except serial.SerialException as e:
                print("Error communicating with device:", e)
            finally:
                ser.close()  # Close the serial port

def delout ():
    # Check output variable existence
    if var['output'] is None:
        print("Output file path is not defined.")
    # Check output file existence
    elif not os.path.exists (var['output']):
        print (f"File {var['output']} does not exist.")
    else:
        os.remove(file)

def print_val (args: str):
    for arg in args:
        if arg not in var:
            print (f"{arg}:\nUnknown variable.")
        else:
            print(f"{arg}:\n{var[arg]}")

def launch_console ():
    print (""",------.       ,--.               
|  .---',--.--.`--' ,---.  ,---.  
|  `--, |  .--',--.(  .-' | .-. : 
|  |`   |  |   |  |.-'  `)\   --. 
`--'    `--'   `--'`----'  `----' 
                                  
FRISE of the INRAE meets Agilent 34970A.
Please enter a command. To get help, enter `help`.
    """)
    while True:
        cmd, *args = shlex.split(input('>> '))

        if cmd == 'delout':
            delout()
        elif cmd == 'exit':
            break
        elif cmd == 'help':
            print ("""List of commands:
delout          delete the outout file
exit            exit the command prompt
help            get the list of commands
load <file>     load a configuration file
print <args>    print variable defined in the configuration file
start           start acquisition
stop            stop acquisition
                   """)
        elif cmd == 'load':
            # Need to verify input length and type
            load (args[0])
        elif cmd == 'print': # DO NOT WORK, CHANGE VARIABLES TO DICT. REQUIRED
            print_val (args)
        elif cmd == 'start':
            pass
        else:
            print (f"Unknown command: {cmd}")
            


def launch_api ():
    # Graphic or console mode
    if graphicMode:
        pass
    else:
        launch_console ()

def main():
    # Get the configuration file
    reset_var ()
    #getConfig (r'/home/dthomas/Documents/configdevice.txt')
    
    # Launch api
    launch_console ()
    #channels = getConfigCSV (r'/home/dthomas/Documents/configchannel.csv')

    # Send command to the station
    #sendCommand ()

    # Output


if __name__ == "__main__":
    main()

