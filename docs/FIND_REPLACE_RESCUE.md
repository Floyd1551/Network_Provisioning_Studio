# Find and test, replace a switch, rescue a locked switch

These three tools were built and tested against simulated switches. The SFP list was also checked against a capture from a real Catalyst 3750-X. **None of them has been run on real hardware yet.** Try them on equipment that is not in use first.

## Find and test

Choose **Tools**, then **Find and test…**, or select a port and choose **Test port…**.

| What | How | Works on |
|---|---|---|
| Which port does this cable go to? | Start watching, then unplug the cable. The port that loses its link is named. | Every switch the app can read |
| Where is this device? | Enter its name, IP address or MAC address. | Every switch for names and MAC addresses. IP addresses need Cisco IOS, or this computer must know the device. |
| Test port | Counts damaged frames for 10 seconds, so errors that happen now are told apart from old ones. Only reads. | Cisco IOS / IOS-XE |
| Test cable… | Measures the four wire pairs and says how far away a break is. It can interrupt the link, so the app asks first. | Copper ports of Cisco IOS / IOS-XE switches that have this test |
| SFP modules | Compares light, temperature, voltage and laser current with the module's own limits, and explains what to do. | Cisco IOS / IOS-XE, for modules that report readings |

The light level of each module is remembered on this computer. If a module receives 3 dB less than its best earlier reading, which is half the light, the app says so before the link fails.

A module without readings is shown as **Not known**, never as good. Many copper and low-cost modules report nothing.

## Replace a switch

1. Connect to the old switch once with this version, if it still works. The app remembers what it reads.
2. Connect to the new switch. It can be of another brand.
3. Choose **Tools**, then **Replace a switch…**, and pick the old one.
4. Check the list of ports. The app proposes the same position where it can, and a spare port otherwise. Change any of them.
5. Save the cable list if you want it on paper.
6. Choose **Stage these settings**, then review and apply as usual. Undo works as for any other change.
7. Unplug the old switch, then use **First-time setup…**, which is filled in with the old name and address.

Moved: port descriptions, on or off, access and trunk VLANs, voice VLAN, power, speed, duplex, PortFast, BPDU Guard, VLANs, and bundles where the new brand supports them in this app. Anything the new switch cannot do is listed.

Not moved: logins, routing, access lists, SNMP, DHCP servers, QoS and spanning tree priorities. For Cisco IOS switches the app names the ones the old switch had.

## Rescue a locked switch

For a used Cisco Catalyst 2960, 3560 or 3750 whose password nobody knows. Choose **Rescue a locked switch…** on the start page. You need the console cable and must be able to press the switch's **Mode** button. Only do this on equipment you own or were asked to work on.

- **Keep its settings and add a new login** loads the old configuration again and adds your login.
- **Start fresh** starts the switch like a new one.

The app follows [Cisco's own procedure](https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst3750x_3560x/software/release/15-0_2_se/configuration/guide/3750x_cg/swtrbl.html). It renames the saved configuration and checks the result before it goes on. It does not delete it, so the old passwords also stay in the switch's storage.

The exception is a switch whose owner turned password recovery off. That switch can only erase its configuration and VLANs. The app asks before that happens, and a No leaves the switch as it was.

The old settings are not loaded when they contain their own login rules (`aaa new-model`) or another console speed, because either could lock you out again. The switch then starts without them, and they stay in its storage.

Not covered: switches in a stack, and other models. The window links to the makers' guides for the Catalyst 3650, 3850 and 9000, Cisco 2900 routers and Juniper EX.
