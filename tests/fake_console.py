"""A scripted serial device that answers only at its own speed."""


class FakeConsole:
    def __init__(self, respond, baud=9600, boot=()):
        self.respond, self.device_baud = respond, baud
        self.baudrate, self.is_open = 9600, True
        self.queue, self.written, self.boot = [], [], list(boot)

    def _emit(self, data):
        if data: self.queue.append(data if self.baudrate == self.device_baud else b"\x00\xf8\x80\xff\x00\xfe")

    @property
    def in_waiting(self): return len(self.queue[0]) if self.queue else 0

    def read(self, count):
        if not self.queue and self.boot: self._emit(self.boot.pop(0))
        return self.queue.pop(0) if self.queue else b""

    def write(self, data):
        self.written.append(data)
        if self.baudrate == self.device_baud: self._emit(self.respond(data.replace(b"\x15", b"")))
        else: self._emit(b"noise")

    def reset_input_buffer(self): self.queue.clear()
    def close(self): self.is_open = False


class CiscoConsole:
    """Login states of an IOS console, including rejection and enable."""
    def __init__(self, username="admin", password="pw", secret="en", host="SW-01", state="user"):
        self.username, self.password, self.secret, self.host, self.state = username, password, secret, host, state
        self.name, self.log = "", []

    def prompt(self):
        return {"user": b"\r\nUsername: ", "pass": b"\r\nPassword: ", "exec": f"\r\n{self.host}>".encode(),
                "enable": b"\r\nPassword: ", "priv": f"\r\n{self.host}#".encode()}[self.state]

    def __call__(self, data):
        line = data.decode().rstrip("\r")
        self.log.append((self.state, line))
        if self.state == "user" and line: self.name, self.state = line, "pass"
        elif self.state == "pass":
            good = line == self.password and self.name == (self.username or self.name)
            self.state = "exec" if good else ("user" if self.username else "pass")
            if not good: return b"\r\n% Login invalid\r\n" + self.prompt()
        elif self.state == "exec" and line == "enable": self.state = "enable" if self.secret else "priv"
        elif self.state == "enable":
            self.state = "priv" if line == self.secret else "exec"
            if self.state == "exec": return b"\r\n% Bad secrets\r\n" + self.prompt()
        return self.prompt()
