# From a first idea to a saved change

## Stage, run, write to memory

The strip under the ports shows where a change is.

1. **Staged.** Edits wait in the app. Nothing has been sent. **Review and apply** shows the exact commands.
2. **Running.** The device uses the new settings, but on most brands a reboot undoes them. Check that everything still works. **Undo last change** puts the earlier settings back, after the same review.
3. **In memory.** **Write to memory** keeps the running settings after a reboot. It keeps everything that is running, including changes made outside this app.

Juniper switches keep a change as soon as it is applied, so step 3 is not needed there.

## What is read again after a change

Changing a few ports does not read the whole device again. On Cisco IOS and IOS-XE:

- Before the review, and again just before sending, the app asks when the configuration last changed. If that moved, it reads the whole configuration: the review then starts from the new one, and a change that was already reviewed is not sent. The settings of the ports in the change are also compared line by line.
- Afterwards it reads back only those ports: settings, link and power. The software version, hardware and neighbors are kept from before.
- More than 12 ports, VLAN changes, a failure, or a switch that does not say when it was last changed: the whole configuration and the port tables are read, but still not the software version.

Other brands compare the whole configuration each time and skip only the software, hardware and neighbors.

If someone else changes another port in the few seconds while yours is being applied, the app cannot see that until you press **Refresh**. Writing to memory always compares the whole configuration first, so such a change is never saved unnoticed.

A port that just came up shows its neighbor after the next **Refresh**.

## Warnings before you apply

The review warns when a change touches a port that leads to another switch or router, a trunk, a port with several devices behind it, or the port this computer uses. The warnings depend on what the switch reports about its neighbors. **No warning does not mean no risk.**

## Undo

Undo compares the settings recorded before and after the change with the settings now. It puts back only what that change did, and leaves anything that was changed again later. It works for ports and VLANs on switches. It is not available for:

- first-time setup, routers, firewalls and other equipment;
- changes made before this feature existed;
- changes whose result could not be read back.

A new VLAN is deleted again on Cisco IOS only. On other brands it stays, and the app says so. The full configuration from before each change is always in its backup folder, under **History**.

## How saving is confirmed

A save counts only if the device gives a known answer, or if the saved configuration read back matches the running one.

| Brand | Command | Proof |
| --- | --- | --- |
| Cisco IOS / IOS-XE | `write memory` | `[OK]` |
| Cisco ASA | `write memory` | `[OK]` |
| Cisco NX-OS | `copy running-config startup-config` | "Copy complete", or compare |
| Cisco Small Business | `copy running-config startup-config`, answers yes to overwrite | Its message, or compare |
| PLANET GS-5220 | `copy running-config startup-config` | "Saving … bytes to flash:startup-config" |
| Arista EOS | `copy running-config startup-config` | "Copy completed successfully", or compare |
| Aruba AOS-CX | `write memory` | "[Success]", or compare |
| ProCurve / ArubaOS-Switch | `write memory` | `show config status` |
| HPE / H3C Comware | `save force` | Its message, or compare |
| Huawei VRP | `save`, answers yes to continue | Its message, or compare |
| Extreme EXOS | `save configuration`, answers yes to overwrite | Its message |
| Dell OS10, TP-Link JetStream, Ruckus FastIron | `write memory` or `copy running-config startup-config` | Compare |

None of these has been tried on hardware. The exact wording for Huawei, Cisco Small Business and AOS-CX could not be confirmed from the makers' documents. If the wording differs, the app says that the save was not confirmed rather than claiming success.

## First-time setup

For a new or erased **Cisco IOS or IOS-XE switch, over the console cable**. It sets the name, an administrator login, an address, a gateway and secure remote login (SSH). You review the commands, with the password hidden. It refuses switches that already use `aaa new-model`, so that nobody is locked out.

An erased switch first asks whether to run its own setup. The app asks you before skipping that question. Newer IOS-XE versions then insist on an enable password; the app opens Raw console for you to choose it.

## Network plan

**Plan** draws your network. Devices you connect to are added with the neighbors they report, unless you turn that off. Solid outlines were found; dashed ones are planned.

- Drag devices to move them. Select one to edit it. What you type is kept when the device is read again.
- **Address plan** lists your networks and suggests free ranges. It can stage the missing VLANs on the connected switch.
- **Checks** looks for shared addresses, overlapping networks, ports used twice, loops and devices that are not connected. It checks the drawing, not the live network.
- You can keep several networks, and save a picture or a list.

Only neighbors that announce themselves (CDP or LLDP) are found. Most computers, printers and home routers do not, so add those by hand. A cable that was removed stays in the plan until you remove it there.

## Report a problem

This makes a text with the app version, the device model and firmware, the log and the session. It removes the passwords and keys it recognizes. Names, usernames and addresses stay. Read it before you share it. The app sends nothing by itself.
