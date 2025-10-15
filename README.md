# datac

##  Installation
### Ubuntu / Debian
Python packages: pyserial, aiofiles...

Add access permissions to ```ttyS0``` to User then REBOOT your computer : 
    
    sudo usermod -a -G dialout $USER
    reboot

Verify permissions with

    groups

It should display ```dialout```.
