# Health check and network binder

## Health check

Choose **Tools**, then **Health check…** on the Device page. It looks for risky or wasteful settings on the connected switch and explains each one.

- It judges what was last read. The only extra question it asks a Cisco switch is `show vstack config`, which shows whether Smart Install is on.
- Nothing is sent from the health check. **Stage this fix** adds the fix to your waiting changes. **Review and apply** then shows the exact commands, takes a backup and reads the result back. The fixes can be undone.
- Untick any port you do not want to include. Ports with nothing plugged in start out unticked, because a device that is only switched off looks the same as an empty port.
- **What was checked** also lists what was not checked. No finding does not mean no risk.

| Checked on | What |
| --- | --- |
| All switches | Ports stopped by an error, slow links, missing VLANs, spare cables that could be bundled, open unused ports, missing descriptions, trunks that carry every VLAN, well-known SNMP passwords |
| Cisco IOS and Nexus | PortFast and BPDU Guard on ports for computers and phones |
| Cisco IOS / IOS-XE | Half-duplex links, ports that can turn into a trunk by themselves, logins, Telnet, the switch's web page, Smart Install, readable passwords, spanning tree, time server |

These have an automatic fix: missing VLANs, trunk-prone ports, loop protection, unused ports, descriptions, the web page, Smart Install and readable passwords. The rest say what to do.

How well a check works depends on what each brand reports. It does not look up known faults in the switch's software.

## Network binder

Choose **Network binder…** on the Plan page to save one document with your devices, serial numbers, diagram, address plan, port maps, port lists, cable labels and change history. Save it as a PDF to print, or as a web page.

- It includes the devices in the current plan that were read by this version or later. You do not need to be connected.
- **Keep this file up to date** writes the file again whenever a device is read or changed. If the file is open in a program that locks it, the app says that it was not updated and tries again after the next reading.
- The app keeps what the binder needs in its own folder on this computer. That is names, models, serial numbers, addresses, port settings and what was plugged in. It does not include configuration text or passwords.
- The binder still describes your network in detail, so share it with care. Health check results are left out unless you ask for them.
- The change history lists only changes made with this app.
