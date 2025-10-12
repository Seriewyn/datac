import asyncio
import shlex
from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

current_task = None  # Variable to hold the reference to the running task

async def start(session, f) -> None:

    i: int = 0
    while i < 10:
        f.write(f"{i}\n")
        f.flush()  # Ensure the buffer is written to the file
        await asyncio.sleep(1)
        i += 1
    current_task = None

def stop() -> None:
    global current_task
    if current_task:
        current_task.cancel()
        current_task = None

async def handle_commands(f) -> None:
    global current_task
    session = PromptSession()

    while True:
        with patch_stdout():
            user_input = await session.prompt_async('>> ')
        cmd, *args = shlex.split(user_input)

        if cmd == 'start':
            if current_task is None or current_task.done():
                with patch_stdout():
                    user_input = await session.prompt_async("File already exists. Do you want to append data at the file end? [y/n] ")

                if user_input.lower() != 'y':
                    print('As pressed "n"')
                else:
                    current_task = asyncio.create_task(start(session, f))
            else:
                print("Task already running")
        elif cmd == 'stop':
            stop()
        elif cmd == 'exit':
            stop()
            break

def main() -> None:
    with open('/home/dthomas/Documents/frise/out.csv', "w") as f:
        asyncio.run(handle_commands(f))

if __name__ == "__main__":
    main()

