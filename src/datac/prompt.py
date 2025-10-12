from datac.commands import *
from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.styles import Style
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
import asyncio
import os

def get_short_path():
    """Get the current working directory, collapsed to ~ if within the home directory."""
    home_dir = os.path.expanduser('~')
    current_path = os.getcwd()
    
    if current_path.startswith(home_dir):
        short_path = '~' + current_path[len(home_dir):]
    else:
        short_path = current_path
    
    return short_path

async def dynamic_prompt():
    # Define prompt color
    style = Style.from_dict({
        # User input (default text)
        ''          : '#EEEEEC',
        # Prompt
        'name'      : 'bold #00aa00',
        'colon'     : 'bold #00ffff',
        'path'      : 'bold #3465A4',
        'pound'     : '#EEEEEC'
        })
    
    # Define prompt message
    current_path = get_short_path()
    message = [
            ('class:name',      'datac'),
            ('class:colon',     ':'),
            ('class:path',      current_path),
            ('class:pound',     '$ ')
            ]
    return message, style


async def interactive_shell() -> None:
    """Interactive shell should be wrapped by asyncio.run. 
    Users should use launch_shell.
    """

    print(""",------.       ,--.
|  .---',--.--.`--' ,---.  ,---.
|  `--, |  .--',--.(  .-' | .-. :
|  |`   |  |   |  |.-'  `)\   --.
`--'    `--'   `--'`----'  `----'

FRISE of the INRAE meets Agilent 34970A.
Please enter a command. Type "help" for more information.
    """)

    #reset_var()
    global current_task
    current_task = None
    global fp

    session = PromptSession()

    while True:
        with patch_stdout():
            message, style = await dynamic_prompt()
            user_input = await session.prompt_async(message,
                    style=style,
                    auto_suggest=AutoSuggestFromHistory())

        # Parse the input
        parts = user_input.split()
        if not parts:
            continue

        cmd = parts[0]
        args = parts[1:]

        # Action based on commands
        if cmd == 'cd':
            if len(args):
                change_directory(args[0])
            else:
                print("Error: syntax `cd <path/to/directory>`")
    
        elif cmd == 'delout':
            delout()

        elif cmd == 'exit':
            stop(False)
            break

        elif cmd == 'help':
            print("""List of commands:
cd <path>               change directory  
delout                  delete the outout file
exit                    exit the command prompt
help                    get the list of commands
load <file> <section>   load a configuration file
ls <path>               list directories and files
print <args>            print variable defined in the configuration file
start                   start acquisition
stop                    stop acquisition""")

        elif cmd == 'load':
            if len(args) == 0:
                print("Syntax `load <file> (<section>)`.")
            elif len(args) == 1:
                device = load(args[0], 'Default')
            else:
                device = load(args[0], args[1])

        elif cmd == 'ls':
            if len(args) == 0:
                list_files('.')
            else:
                list_files(args[0])

        elif cmd == 'print':
            print_val(args)

        elif cmd == 'start':
            if current_task is None or current_task.done():
                current_task = asyncio.create_task(device.scan())
            else:
                print("Acquisition is already running. Use `stop` command to stop it early.")

        elif cmd == 'stop':
            stop(True)

        else:
            print(f"Unknown command: {cmd}. Type `help` to obtain a list of commands.")

def launch_shell() -> None:
    """Launch an interractive shell.
    """

    asyncio.run(interactive_shell())
