"""Write the running configuration to memory, so that it survives a reboot. Sent only when the user asks."""
import re
from types import SimpleNamespace
from .model import ChangeSet

FAILED = re.compile(r"(?i)\berror!|\baborted\b|\bfailed\b|\bcancell?ed\b|\bunable to\b|not enough (?:space|memory)|no space left")
# Lines that only describe a configuration file, and differ between the running and the saved copy.
HEADERS = re.compile(r"(?i)^\s*(?:[!#].*|using \d+.*|building configuration.*|(?:current|startup|running)[ -]config.*|\S*config data location.*|return)?\s*$")


def essence(text): return [line.rstrip() for line in text.splitlines() if not HEADERS.match(line)]


def send(service, command, question):
    """Send the save. Some brands ask whether to overwrite; the user has already said yes to that."""
    answer = getattr(service.transport, "answer", None)
    if answer is None: return service.execute(command)
    service.log("> " + command)
    output = answer(command, question)
    service.log(output or "(prompt returned)")
    refused = getattr(service.driver, "is_error", None) or service.driver.error
    if refused(output): raise RuntimeError(f"Device rejected {command}:\n{output}")
    return output


def proven(service, output, running):
    """Whether the device showed that the save worked, by its answer or by what it now holds."""
    driver = service.driver
    if FAILED.search(output): return False
    if re.search(getattr(driver, "save_confirmed", r"\[OK\]"), output): return True
    check = getattr(driver, "save_check", "")
    if not check: return False
    saved = service.execute(check, required=False)
    if driver.save_same: return bool(re.search(driver.save_same, saved))
    return bool(essence(saved)) and essence(driver.normalize_config(saved)) == essence(driver.normalize_config(running))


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
        output = send(service, command, getattr(service.driver, "save_question", ""))
        if not proven(service, output, current): raise RuntimeError("The device did not confirm the save. Check it in Raw console.\n" + output)
    except Exception as error:
        store.finish(path, "save to startup not confirmed", f"> {command}\n{output}\nERROR: {error}")
        raise
    store.finish(path, "saved to startup", f"> {command}\n{output}")
    return path
