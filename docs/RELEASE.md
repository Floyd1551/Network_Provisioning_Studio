# Windows deployment — v1.0 release candidate 2

## Install and launch

For a normal installation, download `NetworkProvisioningStudio-1.0.0rc2-Setup-x64.exe` and run it. Setup installs for the current Windows account, adds a Start menu entry and offers an optional desktop shortcut. Launch from Start. Remove the app using Windows Settings > Apps > Installed apps; saved data and credentials are preserved. The installer and application are unsigned.

The portable ZIP remains available as an alternative:

1. Extract the entire `NetworkProvisioningStudio-1.0.0rc2-windows-x64.zip` archive into a writable folder.
2. Open the extracted `NetworkProvisioningStudio` folder.
3. Run `NetworkProvisioningStudio.exe`. Keep `_internal` alongside the executable.

Python, a web server and administrator rights are not required. The portable x64 build needs no installation. The executable is unsigned; organizational application controls may require approval. USB serial adapters still require their manufacturer's driver.

Start the app, then plug in a USB console cable. It finds the console speed, asks for a login if needed, identifies the device and opens it. You can also choose the port and speed yourself, or connect to routers and firewalls over SSH or HTTPS. Demo is no longer a connection choice.

The three configuration workspaces are **Device**, **Routers** and **Firewalls**. Use a provisioning wizard or a settings form to stage changes, review the native commands/payloads, then approve application. Simulations are retained only for automated verification.

## Data and upgrades

User data stays in `%LOCALAPPDATA%\VisualSwitchConfigurator`, outside the release folder. Saved passwords remain in Windows Credential Manager. Configuration backups can contain device secrets. Protect the data folder and review backups before sharing them.

Close the app before upgrading. Back up the data folder, extract a new release into a separate directory, then launch its executable. Do not copy individual DLLs or executables between release folders. Removing the release folder does not delete saved data or credentials. Credentials must be removed with **Forget credentials** in Saved devices while the profile is still present.

## Release scope

- Thirteen switch platforms, five of them through command libraries.
- Six other device types through command libraries: Cisco AireOS wireless controllers, APC rack power strips, APC and CyberPower battery backups, and Opengear and Lantronix SLC console servers.
- Five router/firewall platforms that can be configured by command line, and three that are view-only there: PAN-OS, Check Point Gaia and SonicOS. Those three have separate firewall API rule adapters.
- Twelve provisioning wizard scenarios, saved inventory and optional secure credentials, native review, configuration backups, readback verification and bounded network service scenarios.
- Initial interface cleanup: consistent release branding, workflow guidance, focus/hover feedback, table styling and empty-state help.
- Platform support is feature-specific; consult the platform, router/firewall, network-services and firewall-API documents before connecting devices.

**This is a software release candidate for local review and lab qualification. It is not a hardware-qualified production release.** No physical devices have been tested. Cisco 3750X-48 is the intended first qualification target; its exact firmware, SKU and license still need recording. Port and VLAN changes on switches can be undone after review; nothing is rolled back automatically. Failed or partially applied configurations require manual inspection and recovery.

## Verification and rebuild

The source test suite covers parsers, scenario planning, transaction guards, simulated deployment/readback, credential handling and GUI workflows. The build script stops on any test failure. The packaged executable then runs an isolated offline smoke check: discovery demos for every switch, router and other device type, all three API deploy/readback demos, real transport imports and all eight GUI pages. `smoke-report.json` records the result; no user data or network endpoint is used.

Rebuild from the source folder with Python 3.11+ and a project virtual environment:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build-release.ps1
```

This invocation changes execution policy only for that process. `requirements-build.txt` pins the tested dependency set. `build-manifest.json` records the actual Python/platform/package versions. The ZIP is accompanied by a SHA-256 file. The build includes dependency license files under `third-party-licenses`; these dependencies retain their own licenses. Packaging uses [PyInstaller's folder bundle](https://pyinstaller.org/en/stable/operating-mode.html).

To build the installer, install Inno Setup 6 and run `powershell -NoProfile -ExecutionPolicy Bypass -File .\build-installer.ps1`. This runs the release build and tests before compiling Setup. `-SkipBuild` reuses an already verified portable build; `-Compiler` accepts an explicit `ISCC.exe` path. The source icon is `src/switch_configurator/assets/app.svg`; regenerate its seven-size ICO with `.venv\Scripts\python.exe tools/make_icon.py` after editing the SVG. Setup uses a stable application ID so subsequent installations update the same app. It never deletes the separate user data folder or Windows Credential Manager entries.

The package has been checked on the build machine. A clean Windows machine check, signing/installer decisions and exact-device qualification remain release acceptance work.

## Added after RC2, not yet in a published build

- **Stage, run, write to memory:** a strip shows where each change is, with undo and save next to it. Saving now works on every supported switch brand that needs it.
- **Undo** for port and VLAN changes on switches, from the Device page or History.
- **Warnings** when a change touches a link to other equipment or the port this computer uses.
- **First-time setup** for new or erased Cisco IOS/IOS-XE switches, over the console cable.
- **Network plan:** a diagram, device list and address plan that fill in from connected devices and can be edited.
- **Problem report** and a local log, with recognized passwords removed.
- **Open source** under Apache-2.0.
- **Fixes:** long device names no longer stop a change on Cisco IOS, and a log message after the prompt no longer causes a timeout.

See [the change workflow](CHANGE_WORKFLOW.md) for details and limits. All of it has been tested against simulated devices only.

## New in RC2 since RC1

- **Automatic connection** over USB console cables: speed detection, login, identification, retry and link checks.
- **Front panel** view of switch ports, with neighbors and learned addresses where the device reports them.
- **More devices:** five more switch families and six other device types, through command libraries you can extend.
- **Routers and firewalls over the console cable**, with an interface view. Ports can be turned on and off on IOS/IOS-XE, FortiOS, Junos and RouterOS.
- **Save to startup** on Cisco IOS/IOS-XE switches and routers, so changes survive a reboot.
- **Fix:** the clock line that older Cisco IOS adjusts by itself (`ntp clock-period`) no longer counts as a configuration change.
- Port scans run in the background, with visible progress and clear errors.

All of this has been tested against simulated devices only.
