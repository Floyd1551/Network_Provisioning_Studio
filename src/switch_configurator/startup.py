"""Save the running configuration so that it survives a reboot. Sent only when the user asks."""
import re
from types import SimpleNamespace
from .model import ChangeSet


def save(service, store, *, driver_id, platform, hostname, running, normalize):
    """service.driver.save_command does the saving. Returns the backup folder."""
    command = service.driver.save_command
    if not command: raise ValueError("Saving is not needed or not supported on this platform.")
    current = service.execute(service.driver.running_command)
    if normalize(current) != normalize(running):
        raise RuntimeError("The configuration changed since it was last read, so nothing was saved. Refresh, check it, then save again.")
    path = store.begin(SimpleNamespace(running=current, hostname=hostname, driver_id=driver_id, platform=platform), ChangeSet(), [command])
    output = ""
    try:
        output = service.execute(command)
        if not re.search(r"\[OK\]", output): raise RuntimeError("The device did not confirm the save. Check it in Raw console.\n" + output)
    except Exception as error:
        store.finish(path, "save to startup not confirmed", f"> {command}\n{output}\nERROR: {error}")
        raise
    store.finish(path, "saved to startup", f"> {command}\n{output}")
    return path
