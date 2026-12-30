# Network Provisioning Studio

Used enterprise switches are cheap and good, but hard to configure without training. This app lets you plug in a cable, see the ports, change them and undo mistakes, and it lets experienced people do the same work faster. Changes are **staged**, then **running**, then **written to memory** once you are happy. See [the change workflow](docs/CHANGE_WORKFLOW.md), which also covers first-time setup, the network plan and problem reports. A **health check** points out risky settings and stages the fixes, and a **network binder** prints your port maps, labels, diagram and change history: see [health check and binder](docs/HEALTH_CHECK_AND_BINDER.md). You can also **find and test** ports, cables and SFP modules, **replace** one switch with another, and **rescue** a used Catalyst with a lost password: see [find, replace and rescue](docs/FIND_REPLACE_RESCUE.md).

**New here?** Follow the [illustrated how-to guide](docs/HOW_TO.md).

![The front panel of a 48-port Catalyst switch, with each port colored by VLAN](docs/images/readme/front-panel.png)

| | |
| --- | --- |
| ![A PLANET fiber switch in the same front panel view](docs/images/readme/another-brand.png) | ![A network plan with devices, cables and an address plan](docs/images/readme/network-plan.png) |
| ![The exact commands, shown for approval before they are sent](docs/images/readme/review-changes.png) | ![A health check that explains what to fix and why](docs/images/readme/health-check.png) |

The pictures show the app with a simulated sample network.

## Install

Download the latest version from [Releases](https://github.com/Floyd1551/Network_Provisioning_Studio/releases).

**Windows installer:** run the file ending in `Setup-x64.exe` for a per-user installation with an app icon, Start menu entry, optional desktop shortcut and uninstall support. No Python installation or administrator rights required. Saved devices and backups survive uninstall.

**Portable Windows release:** extract the release ZIP and run `NetworkProvisioningStudio.exe`. No Python installation is needed for the packaged app. See [installation, upgrades and release limitations](docs/RELEASE.md). This release candidate is ready for local review and lab qualification; physical-device validation remains pending.

## Supported equipment

![Product support matrix for switches, routers, firewalls and other rack equipment](docs/images/readme/support-matrix.png)

The same details in text: [switches](docs/SUPPORTED_PLATFORMS.md), [routers and firewalls](docs/ROUTER_FIREWALL.md) and [other rack equipment](docs/COMMAND_LIBRARIES.md).

## Run from source

From PowerShell in this directory, with Python 3.11+ installed:

```powershell
.\setup.ps1
.\run.ps1
```

If Python is not on PATH, use `./setup.ps1 -Python 'C:\path\to\python.exe'`. Setup creates a project-local `.venv`. Once installed, `.venv\Scripts\switch-configurator.exe` also launches the application. No web service or account is needed.

For the existing installation, close and reopen the app to load these source updates. If PowerShell blocks `.ps1` scripts, launch the executable directly without changing execution policy:

```powershell
.\.venv\Scripts\switch-configurator.exe
```

## Connect and configure

Demo is no longer among the connection choices. Simulated adapters remain available only to automated tests and the offline release smoke check.

**Plug in a USB console cable while the app is running.** It finds the console speed, asks for a login if the device needs one, enters enable mode, identifies the system and opens it. Connecting only reads from the device.

- **Logins:** type one or pick a saved one. Nothing is sent until you confirm. A login is saved only if you ask and only after it works; secrets are kept in Windows Credential Manager. The app stops after three rejected attempts.
- **Unfamiliar devices, setup questions and unfinished configuration sessions** open in the live terminal instead. The app never answers setup questions.
- **Silent or busy ports** are retried every 15 seconds without interrupting you. A device that is still booting is waited for.
- **Moved or unplugged cables** end the session. Staged changes return if the same device comes back with the same configuration. The app checks the link for 10 minutes after your last operation, then stops so the device can log itself out.
- **Disconnect** releases the port for other programs. **Ignore port** excludes one adapter, and **Connect automatically** turns the feature off. Bluetooth, built-in ports and common maker boards are never opened automatically.

To connect by hand, open **Connection settings**, select a port and choose **Connect**. **Raw console** is there too. Leave the speed on Auto, or pick one to skip detection. Automatic connection covers switches, wireless controllers, power strips, battery backups, console servers, and [routers and firewalls](docs/ROUTER_FIREWALL.md) from Cisco, Fortinet, Juniper, MikroTik, Palo Alto, Check Point and SonicWall.

A visible activity bar and persistent stage messages report scanning, opening the connection, waiting for a console prompt, identifying the OS and reading configuration. Completed scans, successful discovery and errors remain visible. Routers/firewalls use a console cable or SSH, and Firewall APIs use HTTPS; both display operation feedback.

The switch is drawn with its sockets where they are on the front. A linked port holds a plug in its VLAN's color, with the VLAN number on it; an empty socket has no link, × is turned off and ! is stopped by an error. The key under the switch lists the VLANs in use. Select a port to see its settings and what is plugged into it. The side menu opens the console, the device's own output, the history of changes, routers, firewalls and saved devices.

After discovery, select ports or use a provisioning wizard to stage changes, inspect the native commands and approve deployment. Physical-device qualification remains pending.

## Release notes and coverage

A Windows desktop MVP using Python, PySide6, pySerial and SQLite. The GUI edits a vendor-neutral configuration model; platform-specific drivers create native CLI; a serial transport exchanges commands with the switch. Stateful demos exercise each supported platform without hardware. See [supported platforms and limitations](docs/SUPPORTED_PLATFORMS.md).

Version 0.3 adds a **Routers** workspace with SSH connections, static IPv4 interface addressing, static routes, platform-specific traffic rules, FortiOS policy source NAT, RouterOS masquerade, reusable provisioning drafts, native CLI review, backups and readback verification. The existing switch workspace remains available. The installed executable retains its original `switch-configurator.exe` name.

Version 0.4 adds a **Provisioning wizard** in both workspaces. It guides you through scenario selection, settings and a combined draft summary. Twelve scenarios cover branch routing, outbound/service access, routed LANs, static routes, source NAT, access VLANs, guest/camera/server ports, uplinks and unused ports. Unsupported scenarios are disabled. Finish stages changes; the existing review/apply workflow still performs fresh discovery, backups and verification. See [wizard scenarios and examples](docs/PROVISIONING_WIZARD.md).

The current development build also includes **Saved** devices (**Save connected device** fills in the details for you and can capture the current settings): searchable inventory by site/role/model/firmware, optional Windows Credential Manager storage, and connection loading for switch SSH/serial and router SSH. Loading a profile does not connect or deploy. Use **Capture connected device lab evidence** to refresh and save discovery observations. Captures retain configuration secrets and explicitly distinguish demos from live discovery; neither certifies provisioning. See [hardware validation](docs/HARDWARE_VALIDATION.md) and the [requested phase status](docs/IMPLEMENTATION_STATUS.md).

**Coverage is feature-specific, not universal.** Cisco IOS/IOS-XE, Cisco ASA, Fortinet FortiOS, Juniper Junos/SRX, Aruba AOS-CX and MikroTik RouterOS have managed CLI provisioning features. The **Firewalls** workspace adds bounded access-rule provisioning for Palo Alto PAN-OS, Check Point Management and SonicWall SonicOS. Their SSH adapters remain discovery-only. All adapters are experimental and hardware-untested. See the [router/firewall matrix](docs/ROUTER_FIREWALL.md) and [API workflow and restrictions](docs/FIREWALL_APIS.md) before connecting hardware.

Version 0.5 added **Network services**: seven IOS/IOS-XE scenarios for DNS, NTP, DHCP, IPv6 addressing/static routes, OSPFv2 and existing VLAN interface IPv4; Junos supports DNS/NTP. Version 0.6 adds a RouterOS WireGuard interface/peer/route scenario and the three native firewall API adapters. API drafts can be saved, loaded and reviewed with explicit target and policy scope. Services use native review, backups and configuration readback. See [network services](docs/NETWORK_SERVICES.md).

## Command libraries and other devices

Each brand's own commands can be described in a [command library](docs/COMMAND_LIBRARIES.md), a text file the app loads at start. HPE/H3C Comware, HP ProCurve/ArubaOS-Switch, Huawei S-series, Ruckus/Brocade FastIron, Cisco Small Business and PLANET GS-5220 switches, Cisco AireOS wireless controllers, APC rack power strips, APC and CyberPower battery backups, and Opengear and Lantronix SLC console servers work this way. Devices that are not switches show cards for what they contain, such as outlets or access points, with their own reviewed actions.

## Connect a real switch

- Install the USB-console adapter driver; close other programs using the COM port.
- The app connects by itself (8N1, no flow control), or select the COM port and connect by hand.
- **Raw console** is available for manual work and unfamiliar devices. Input is hidden by default for credentials. This is an unrestricted manual terminal, with Enter, Ctrl+C, Ctrl+Z and paging-space controls. It is a simple streaming console, not a full VT emulator.
- After using the raw console, close it and choose **Connect**. The app verifies the OS identity before disabling paging and reading configuration/status. An unknown OS is never treated as Cisco.
- Command support varies by OS family and release. This build has been tested with synthetic fixtures, simulation and scripted serial responses, **not physical switches**. The new drivers are experimental; qualify the exact model and firmware in a lab before operational deployment.

## Implemented scope

- COM discovery; serial connection; model/version identification; raw inventory and stack-member evidence.
- Running-config, VLAN, physical-interface and link-state parsing; optional PoE status.
- What is connected to each port: CDP/LLDP neighbors and learned MAC addresses, including those on port-channels. Formats other than Cisco IOS are unconfirmed on hardware.
- Two-row front panel per stack member with uplinks apart (positions inferred from interface names), VLAN/state grouping, search by neighbor or MAC address, inspector, multi-selection, right-click editing and pending-change markers.
- Every platform: description, administrative state, access/trunk intent, access/native/allowed VLANs and VLAN creation, subject to the platform restrictions below.
- Most platforms also support PoE, speed, duplex, PortFast (edge port) and BPDU Guard; some support voice VLAN. See [the table by brand](docs/SUPPORTED_PLATFORMS.md). Unsupported fields are disabled; loading a profile reports skipped fields.
- VLAN renaming where supported (excluded on Junos and EXOS); built-in role profiles and custom SQLite profiles.
- CLI preview/copy, modeled field diff, current snapshot, before/after backups, command journal, verification and local history.
- Managed read-only command panel plus an exclusive raw serial terminal for login and manual work.

The GUI excludes routed ports, EtherChannel members and template-derived interfaces from bulk editing. Optional command failures are surfaced. Physical placement is inferred from interface names, not a calibrated chassis image. Inventory/stack data is retained as raw evidence, not a full modular chassis model.

## Deployment guarantees and limits

- Only selected intent is sent; changing mode or VLAN membership can require related native/access/tagged membership commands. Review the full CLI. Input is validated before CLI generation; interface identifiers must come from discovery.
- Preview refreshes state. Apply re-reads configuration and stops if it differs from the reviewed snapshot. Avoid concurrent administrators. Junos additionally locks the candidate exclusively and checks active configuration again under that lock.
- Backups and intent must be written before configuration commands begin. Commands/responses are journaled as they execute. CLI errors stop further configuration; after-state collection is attempted.
- Verification compares requested fields against a fresh parsed configuration and reports selected ports in error/inactive states. It does not prove end-to-end connectivity or that a disconnected port will establish a link. Unsupported or incomplete required discovery fails closed.
- Most platforms apply commands sequentially; failures can leave partial changes. Full original configuration is retained for operator-led recovery. Junos uses a candidate, requires a clean candidate, and runs `commit check` then `commit`; cleanup discards only this session's uncommitted edits. There is no automatic rollback of committed changes.
- Parser defaults represent common IOS defaults, not every platform's effective behavior. Global inherited STP settings, advanced PoE options, templates and unusual interface syntax need further platform-specific qualification.
- **Junos changes are committed and persist across reboot.** Other drivers change the running configuration only; **Write to memory** keeps it after a reboot. The review dialog explains this distinction. No reload is performed.
- Raw console deliberately bypasses managed deployment safeguards. Opening it disconnects managed access and clears staged changes; reconnect to discover state afterward. Raw output is not persisted, but may contain credentials echoed by the device.
- Backups and history live under `%LOCALAPPDATA%\VisualSwitchConfigurator`. Configuration may contain secrets. Files are plaintext and inherit the local user's directory permissions.

## Architecture

```text
app.py          Qt views, selection, field editor, review dialog, async workers
model.py        Device/port/changeset model, profiles, validation
driver.py       Cisco IOS parsing, CLI generation, verification
vendors/        OS registry, native parsers, capabilities and command generation
samples.py      Synthetic native CLI fixtures (not captured hardware output)
vendor_demo.py  Stateful demonstrations for the additional platforms
service.py      Discover → preview → backup → apply → verify orchestration
transport.py    Transport protocol, pySerial implementation, stateful simulator
terminal.py     Exclusive raw serial console
console_probe.py  Console speed detection
autoconnect.py  Which port to try, and when
logins.py       Saved logins; login_ui.py asks for them
storage.py      SQLite profiles/history and filesystem backup journal
provisioning/   Router/firewall models, native drivers, SSH, demos and Qt workspace
```

Network I/O runs in worker threads. Only one managed operation owns the transport at a time. Vendor logic has no dependency on Qt or serial I/O, so future vendor/SSH/NETCONF implementations can use the same UI model.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests cover discovery, multi-port apply/readback, command injection, VLAN validation, stale previews, disk failures, partial deployments, silently ignored commands, profiles, parser behavior, pagination and fragmented serial prompts. Additional tests exercise every new driver, native command syntax, additive VLAN removal, unsupported OS rejection, Junos candidate ownership and positive commit-check acknowledgement. Qt offscreen tests exercise platform selection, disabled controls and the review/apply workflow, and render UI images. These tests do not constitute hardware qualification.

## Next milestones

Hardware fixture captures across supported OS families and releases; managed policy deployment for PAN-OS, Check Point and SonicOS; IPv6, dynamic routing, VPN, DHCP, DNS/NTP and advanced firewall inspection; accurate chassis/module templates; durable rollback; SSH in the Layer 2 switch workspace; a signed Windows installer. These remain outside this release. Router/firewall SSH, standalone routed IPv4 addressing and static routes are implemented within the documented per-platform limits.

Command reference used for STP behavior: [Cisco PortFast and BPDU Guard](https://www.cisco.com/c/en/us/support/docs/lan-switching/spanning-tree-protocol/10586-65.html), [Cisco IOS-XE layer 2 commands](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-9/command_reference/b_179_9300_cr/layer_2_3_commands.html).

## License

Created by Floyd1551. Copyright 2026 Floyd1551 and Network Provisioning Studio contributors.

Open source under the [Apache License 2.0](LICENSE). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Bundled components keep their own licenses.
