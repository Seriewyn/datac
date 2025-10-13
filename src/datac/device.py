# In test connection, change the if condition to except



import serial

def select_device(name: str, **kwargs) -> None:
    """Build an instance of a device from its `name`.

    Args:
        name (str): Name of a given device (case=insensive)
        kwargs (optional): Named args that served as 
            initialisation parameters for the device
    """

    match name.lower():
        case 'agilent34970a':
            dev = Agilent34970A(**kwargs)
        case _:
            print("Error: unrecognized device name.")
            return
    return dev

class SerialDevice:
    def __init__(self, 
            port: str,
            baudrate: str,
            bytesize: str,
            parity: str,
            stopbits: str):
        """SerialDevice contains common methods and attributes to open/close
        connections to serial device. All parameters are mandatory.

        Args:
            port (str): Port name (Windows: 'COM1', 
                GNU/Linux: '/dev/ttyS0', '/dev/ttyUSB0')
            baudrate (str): Baud rate (ex: '9600', '115200')
            bytesize (str): Number of date bits ('5', '6', '7', or '8')
            parity (str): Enable parity checking ('None', 'Even',
                'Odd', 'Mark', 'Space')
            stopbits (str): Number of stop bits ('1', '1.5' or '2')
        """

        self.port: str = port
        self.baudrate: str = baudrate
        self.bytesize: str = bytesize
        self.parity: str = parity
        self.stopbits: str = stopbits

        # self.serial is an object returned by serial.Serial
        self.serial = None

    def open_port(self) -> None:
        """Wrapper of pyserial open port function.
        
        Return:
            _ (object): serial object
        """
        
        # Byte size cases
        match self.bytesize:
            case '5':
                bytesz = serial.FIVEBITS
            case '6':
                bytesz = serial.SIXBITS
            case '7':
                bytesz = serial.SEVENBITS
            case '8':
                bytesz = serial.EIGHTBITS
            case _:
                bytesz = serial.EIGHTBITS
                print("Unexpeted byte size. Fallback to eight bytes.")

        # Parity cases
        match self.parity.lower():
            case 'none' | 'n':
                par = serial.PARITY_NONE
            case 'even' | 'e':
                par = serial.PARITY_EVEN
            case 'odd' | 'o':
                par = serial.PARITY_ODD
            case 'mark' | 'm':
                par = serial.PARITY_MARK
            case 'space' | 's':
                par = serial.PARITY_SPACE
            case _:
                par = serial.PARITY_NONE
                print("Unexpected parity. Fallback to parity none.")

        # Stopbits cases
        match self.stopbits:
            case '1':
                stopb = serial.STOPBITS_ONE
            case '1.5':
                stopb = serial.STOPBITS_ONE_POINT_FIVE
            case '2':
                stopb = serial.STOPBITS_TWO
            case _:
                stopb = serial.STOPBITS_ONE
                print("Unexpected stopbits. Fallback to stopbits one.")

        # Open serial port
        try:
            self.serial = serial.Serial(self.port,
                                        int(self.baudrate),
                                        bytesz,
                                        par,
                                        stopb,
                                        timeout=1) 
        except serial.SerialException as e:
            print("Error initializing communication with device:", e)
        except Exception as e:
            print(e)

    def close_port(self) -> None:
        """Close serial port.
        """

        self.serial.close()
        self.serial = None



class Agilent34970A(SerialDevice):
    def __init__(self, 
            port: str = '',
            baudrate: str = '115200',
            bytesize: str = '8',
            parity: str = 'None',
            stopbits: str = '1',
            **kwargs):
        """Agilent34970A is a subclass of SerialDevice. It contains configuration
        for various measurement devices, scanning channels and opening valves.

        Args:
            port (str): Port name (Windows: 'COM1', 
                GNU/Linux: '/dev/ttyS0', '/dev/ttyUSB0')
            baudrate (str): Baud rate (ex: '9600', '115200')
            bytesize (str): Number of date bits ('5', '6', '7', or '8')
            parity (str): Enable parity checking ('None', 'Even',
                'Odd', 'Mark', 'Space')
            stopbits (str): Number of stop bits ('1', '1.5' or '2')
            kwargs: Garbage collector
        """

        super().__init__(port = port,
                baudrate = baudrate,
                bytesize = bytesize,
                parity = parity,
                stopbits = stopbits)

        # End Of Input (EOI) character
        self.EOI = '\n'

    def test_connection(self) -> None:
        """Test the connection to the device.
        """

        try:
            self.open_port() # Open serial port
            if self.serial is not None:
                try:
                    # Try communication
                    self.serial.write(f'*IDN?{self.EOI}'.encode())
                    response = self.serial.readline().decode('ascii').strip()
                except serial.SerialException as e:
                    print("Error communicating with device:", e)
                else:
                    if response != '':
                        print("Connected to:", response)
                    else:
                        print("Impossible connection.")
                finally:
                    self.close_port()  # Ensure the serial port is closed
        except serial.SerialException as e:
            print("Error initializing communication with device:", e)
        except Exception as e:
            print(e)

    def configure_channel(self, channels: list) -> None:
        """Send the configuration of each channels to the device.

        Args:
            channels (list of list): List of channels with their features
                (tag, name, type,...)
        """
        
        # Reset settings
        self.serial.write(f"*RST{self.EOI}".encode())

        # Send commands corresponding to the channel type
        for channel in channels:
            match channel[2]:
                # Thermocouple type K
                case 'TC_K':
                    cmds = [f"SENS:FUNC TEMP, (@{channel[0]}){self.EOI}",
                            f"SENS:TEMP:TRAN:TC:TYPE K, (@{channel[0]}){self.EOI}"]
                
                # Thermocouple type T
                case 'TC_T':
                    cmds = [f"SENS:FUNC TEMP, (@{channel[0]}){self.EOI}",
                            f"SENS:TEMP:TRAN:TC:TYPE T, (@{channel[0]}){self.EOI}"]

                # Temperature sensor
                case 'PT100':
                    cmds = [f"SENS:FUNC TEMP, (@{channel[0]}){self.EOI}",
                            f"SENS:TEMP:TRAN:TYPE FRTD, (@{channel[0]}){self.EOI}"]
                
                # Volt
                case 'V':
                    cmds = [f"SENS:FUNC VOLT DC, (@{channel[0]}){self.EOI}"]

                # Ampere
                case 'A':
                    cmds = [f"SENS:FUNC CURR DC, (@{channel[0]}){self.EOI}"]

                # Otherwise
                case _:
                    print (f"Unrecognized channel type {channel[2]}")
                    continue
        
            try:
                for cmd in cmds:
                    self.serial.write(cmd.encode())
            except Exception as e:
                print(f"Error channel {channel[0]} configuration: {e}")

    def scan(self, channels_name: list) -> None:
        """Scan the channels.

        Args:
            channels_name (list of str): List of channels name
        Return:
            data 
        """

        # Build the list of channels to scan
        cha_str = ','.join(channels_name)

        # Send the list to the device
        cmd = f"ROOT:SCAN (@{cha_str}){self.EOI}"
        self.serial.write(cmd.encode())
        
        # Launch scan
        cmd = f"INIT{self.EOI}"
        self.serial.write(cmd.encode())
        
        return self.serial.readline().decode('ascii').strip()

    def open_valve(self, channels_name: list) -> None :
        """Open the valves in channels.

        Args:
            channels_name (list of str): List of channels name
        """

        # Build the list of channels
        cha_str = ','.join(channels_name)

        # Send the list to the device
        # Valve opening (CLOSE = closing of electro valve)
        cmd = f":ROOT:CLOSE (@{cha_str});{self.EOI}"
        self.serial.write(cmd.encode())
        
    def close_valve(self, channels_name: list) -> None :
        """Close the valves in channels.

        Args:
            channels_name (list of str): List of channels name
        """

        # Build the list of channels
        cha_str = ','.join(channels_name)

        # Send the list to the device
        # Valve closing (OPEN = opening of electro valve)
        cmd = f":ROOT:OPEN (@{cha_str});{self.EOI}"
        self.serial.write(cmd.encode())
