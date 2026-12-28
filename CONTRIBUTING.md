# Contributing

This project helps people run their own networks, often on used enterprise equipment, without having to learn every brand's command line first. It should also be quick for people who already know it.

## Useful without writing code

- **Try it on real equipment.** Most platforms have only been tested in simulation. Follow [hardware validation](docs/HARDWARE_VALIDATION.md) and tell us the exact model, firmware and what happened. Use a device that is not in service.
- **Report a problem.** Choose **Report a problem** in the app, read the text it makes, remove anything private, and attach it to an issue. Never post a configuration backup: it can contain passwords.
- **Describe a device.** A [command library](docs/COMMAND_LIBRARIES.md) is one text file and needs no programming.

## Changing the code

```powershell
.\setup.ps1
.venv\Scripts\python.exe -m unittest discover -s tests
```

Rules that every change keeps:

1. Connecting only reads. Nothing is changed on a device until the user has seen the exact commands and approved them.
2. A backup is taken before a change, and the result is read back after it.
3. A question from a device is never answered unless the user has already agreed to that answer.
4. Passwords never reach the log, the history, an error message or the database.
5. Do not claim that something works on hardware unless it was tried on that hardware.
6. Write for someone without networking training. Prefer plain words, and explain a term the first time it matters.
7. Keep the interface apart from the logic. A file that does not import Qt today should stay that way.

Add a test for each change. For device output, include a short sample with names, addresses and secrets replaced, and say where the format came from.

By contributing you agree that your work is licensed under the [Apache License 2.0](LICENSE).
