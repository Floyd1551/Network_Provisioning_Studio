# Supported switch platform scope — 1.0 RC3

Support is tied to the operating system and CLI dialect, not every product carrying a manufacturer's name. All drivers are tested with synthetic fixtures and simulators only; no physical hardware has been qualified. Every driver except Cisco IOS / IOS-XE is marked experimental in the application.

Core editing means port description, administrative enable/disable, access/trunk intent, access VLAN, native VLAN, allowed VLANs and VLAN creation. Routed ports, aggregation members and recognized unsupported configuration are excluded from editing. Unrecognized required discovery output stops managed configuration.

| Manufacturer | Target OS / family | Editing scope | Important exclusions |
| --- | --- | --- | --- |
| Cisco | IOS / IOS-XE Catalyst | Core; voice VLAN; PoE auto/never; speed; duplex; PortFast; BPDU Guard | Other Cisco operating systems require separate drivers |
| Arista Networks | EOS | Core; PoE; PortFast; BPDU Guard | Advanced MLAG, inherited configuration and other features are not modeled |
| HPE Aruba Networking | AOS-CX | Core; PoE; speed and duplex; PortFast; BPDU Guard | Instant On is unsupported; ArubaOS-Switch/ProCurve and Comware have their own entries |
| Juniper | Junos EX/QFX with ELS | Core; PoE; speed; duplex; voice VLAN; BPDU Guard; PortFast where RSTP is configured; candidate validation and commit | Non-ELS `port-mode`, inherited groups/interface ranges, routed and aggregated ports are unsupported |
| Extreme Networks | Switch Engine / ExtremeXOS | Core mapped to tagged/untagged VLAN membership; PoE; speed and duplex | Fabric Engine/VOSS and other Extreme OS families are unsupported |
| Dell | SmartFabric OS10, Full Switch mode | Core; PortFast; BPDU Guard | SmartFabric mode, OS6, OS9 and SONiC are unsupported |
| TP-Link | JetStream General-port CLI | Core mapped to PVID and tagged/untagged membership; PoE; speed; duplex; PortFast; BPDU Guard | Other firmware dialects, legacy access/trunk modes and unmanaged switches are unsupported |
| HPE / H3C | Comware 5 and 7 (command library) | Core; PoE; speed; duplex; PortFast | Hybrid, routed and link-aggregation ports are read-only |
| HP / Aruba | ProCurve and ArubaOS-Switch (command library) | Core; PoE; speed and duplex; PortFast; BPDU Guard | Link-group members are read-only |
| Huawei | S-series on VRP 5 (command library) | Core; PoE; speed and duplex; PortFast | Hybrid, routed and Eth-Trunk ports are read-only; CloudEngine is not covered |
| Ruckus / Brocade | FastIron (command library) | Core; PoE; speed and duplex; PortFast; BPDU Guard | Before 08.0.80, trunk ports are read-only |
| Cisco Small Business | 300, 350, 500, 550 and CBS (command library) | Core; PoE; speed and duplex; PortFast; BPDU Guard | On firmware 1.x, allowed VLANs must leave out the native VLAN |
| PLANET | GS-5220 series (command library) | Core; speed; duplex; PortFast; BPDU Guard | Hybrid and link-aggregation ports are read-only; PoE is not covered; other PLANET families are not covered |
| Cisco (additional) | Standalone NX-OS Nexus | Core; speed; duplex; voice VLAN; PortFast; BPDU Guard | ACI mode is unsupported; device-specific reserved VLANs still apply |

- PoE can be edited only on ports that the switch itself lists in its PoE table. If the table is missing or is not recognized, PoE is not offered.
- PortFast and BPDU Guard are the app's names for each brand's own setting, such as edge port or BPDU protection. Where a brand only turns them on or off, "default" is not offered.
- Where a brand sets speed and duplex with one command, choose automatic for both, or a fixed speed with full or half duplex. Fixed 1000 is offered only where the switch accepts it.
- Voice VLAN is offered on Cisco IOS, NX-OS and Junos. Elsewhere, use trunk mode with the computer's VLAN as native and the phone's VLAN allowed.
- A role profile loads the supported fields, uses the nearest value the switch accepts, and names the fields it skipped.
- Port bundles (LACP, EtherChannel) can be made, changed and taken apart on Cisco IOS / IOS-XE, Cisco NX-OS and Arista EOS. Select the ports and choose **Bundle ports…**. New bundles use LACP; an existing bundle keeps its own mode. Routed, vPC and MLAG bundles are view-only.
- Set up the same bundle on the device at the other end. The ports must be the same kind, with the same speed and duplex setting.
- On other brands, bundles cannot be changed yet and their ports are read-only.

## Platform selection and discovery

Select a platform explicitly or choose Auto. Auto checks read-only identity output; TP-Link uses `show system-info`. Explicit selection still verifies the reported OS before setup commands. Discovery and command generation use a separate driver for each dialect. The COM connection is serial only; SSH and NETCONF are not implemented.

The simulated connection uses Cisco IOS when Auto is selected. Choose another platform to exercise its own stateful two-port sample. Samples are hand-authored examples, not hardware captures or complete OS emulators.

## VLAN and persistence differences

- On EXOS and JetStream, a port with one untagged VLAN and no tagged memberships appears as access; a port with tagged memberships appears as trunk. Allowed VLANs means tagged VLANs only and must exclude the native/PVID VLAN. Trunks require a finite, nonempty list, and referenced VLANs must exist or be staged for creation. More complex membership is read-only.
- Some Catalysts (such as the 3750-X) refuse a trunk until its encapsulation is named. Before the review, the app asks the switch about each port that becomes a trunk, and adds `switchport trunk encapsulation dot1q` only where it is needed. Undo leaves that line in place; it has no effect on an access port.
- AOS-CX and OS10 use additive trunk-list commands. The generated plan explicitly removes obsolete memberships before adding the requested list. OS10 requires explicit VLAN lists and limits IDs to 4093.
- Junos and EXOS use VLAN names as configuration keys. Existing VLAN renaming and duplicate names are rejected.
- Junos obtains an exclusive candidate lock, refuses a pre-existing dirty candidate, checks the active configuration under the lock, and requires positive `commit check` and `commit` acknowledgements. A successful commit persists across reboot. It does not use commit-confirmed or automatically undo a completed commit.
- Other drivers affect running configuration only. Choose **Write to memory** after validation to keep the changes after a reboot. See [how saving is confirmed](CHANGE_WORKFLOW.md).
- Mode and membership changes may affect related fields even when those fields were not separately checked. Inspect the exact native CLI in the review dialog before applying.

## Qualification limits

Tests cover the supported sample dialects and safety paths, not all firmware variants or effective inherited defaults. Physical placement is inferred from names. Optional inventory/neighbor commands can be unavailable and are reported. Full model-specific chassis maps, global settings, VLAN deletion, advanced routing, MLAG/stack management and automatic committed rollback are outside this release.

Before using a particular model operationally, validate discovery, generated commands and readback against that model and firmware on a lab switch. Keep a separate console recovery path. Backups are plaintext under `%LOCALAPPDATA%\VisualSwitchConfigurator`.

## Command references

- [Arista EOS CLI](https://www.arista.com/en/um-eos/eos-command-line-interface-cli) and [spanning tree](https://www.arista.com/en/um-eos/eos-spanning-tree-protocol).
- [Aruba AOS-CX 6100 fundamentals](https://www.arubanetworks.com/techdocs/AOS-CX/10.06/PDF/6100/Fundamentals%206100.pdf).
- [Junos display-set](https://www.juniper.net/documentation/us/en/software/junos/cli-reference/topics/ref/command/show-pipe-display-set.html), [configuration modes](https://www.juniper.net/documentation/us/en/software/junos/cli/topics/topic-map/modifying-configuration.html) and [commit workflow](https://www.juniper.net/documentation/us/en/software/junos/cli/topics/topic-map/junos-configuration-commit.html).
- [PLANET GS-5220 command guide](https://planet.com.tw/storage/products/47783/EM-GS-5220%20series%20Command%20Guide_add_GS-5220%20Ultra%20PoE%20%26%20PoE%20Series_v1.7.pdf) and, for trunks, [Microchip port VLAN configuration](https://onlinedocs.microchip.com/oxy/GUID-0E80C6A3-9BB0-4A8B-8AEB-8D56C51607B4-en-US-2/GUID-A29DC401-DB0F-4014-8D53-FD2409E9834A.html).
- [Extreme Switch Engine command reference](https://documentation.extremenetworks.com/switchengine_commands_32.7.1/downloads/SwitchEngine_Command_Reference_32.7.1.pdf).
- [Dell SmartFabric OS10 user guide](https://dl.dell.com/manuals/common/SmartFabricOS-10-5-0-UG-en-us.pdf).
- [TP-Link switching CLI differences](https://www.tp-link.com/us/configuration-guides/q_a_ethernet_switching/) and [system commands](https://www.tp-link.com/us/configuration-guides/managing_system/).
- [Cisco NX-OS Layer 2 interfaces](https://www.cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/104x/configuration/interfaces/cisco-nexus-9000-series-nx-os-interfaces-configuration-guide-release-104x/m_configuring_layer_2_interfaces_9x.html).

These references guided the implementation; they do not certify compatibility with every documented release or feature.
