# Requested phase status

The current build is **1.0.0rc8**. A portable Windows package, dependency manifest, offline executable smoke check and initial interface polish have been added. See [release acceptance and deployment](RELEASE.md). Physical qualification and phase 5 are not implied by the release candidate version.

This status distinguishes implemented software from physical device qualification.

| Phase | Status |
| --- | --- |
| 1 — Vendor provisioning | Initial native access-rule provisioning implemented for PAN-OS, Check Point Management and SonicOS, with platform-specific transactions and simulated API tests. Existing-object and policy-scope limits apply; see FIREWALL_APIS.md. Hardware qualification remains pending. |
| 2 — Hardware validation | Read-only evidence capture implemented. All physical validation pending; Cisco 3750X-48 at home is the intended first lab device, firmware unknown. |
| 3 — Saved inventory and secure credentials | Implemented: searchable site/role metadata, Windows Credential Manager, switch/router SSH, switch serial and firewall HTTPS profiles. PAN-OS vsys and Check Point domain/layer/package/gateway scope can be saved. |
| 4 — Provisioning scenarios | Existing 12 guided scenarios implemented; see PROVISIONING_WIZARD.md. |
| 5 — Recovery | Port and VLAN changes on switches can be undone after review. Routers, firewalls and other equipment have backups only. Nothing is rolled back automatically. Tested in simulation only. |
| Change workflow, first-time setup, network plan, problem report | Implemented; see [CHANGE_WORKFLOW.md](CHANGE_WORKFLOW.md). First-time setup covers Cisco IOS/IOS-XE switches over the console cable. Tested in simulation only. |
| Auto-connect | Implemented for switch platforms over USB console cables: speed detection, login, enable, identification, retry and link checks. Tested against scripted consoles only. |
| Front panel and connected devices | Implemented for all switch platforms: panel per stack member, inferred uplinks, neighbors and learned addresses per port. Tested against synthetic output only; output formats other than Cisco IOS are unconfirmed. |
| Port settings on every brand | Implemented in simulation: PoE, speed, duplex, PortFast, BPDU Guard and voice VLAN where the brand has them, and trunk editing for Ruckus FastIron 08.0.80 or newer and Cisco Small Business. Not yet in a published build. Commands follow vendor documentation where it was available and are untested on hardware. |
| Health check | Implemented in simulation: 22 checks. Where a safe fix exists it is staged for the usual review. Read-only checks were also run on a capture from a real Catalyst 3750-X; the fixes are untested on hardware. Login, web page and Smart Install checks are for Cisco IOS / IOS-XE only. |
| Find and test | Implemented in simulation. Watching for a cable and finding a device work on every switch that can be read. Port, cable and SFP tests are for Cisco IOS / IOS-XE only. The SFP list was checked against a real Catalyst 3750-X capture; readings and the cable test were not. |
| Replace a switch | Implemented in simulation, between brands too. Bundles are moved only to families whose bundles can be changed. |
| Rescue a locked switch | Implemented against a simulated Catalyst that follows Cisco's guide for the 2960, 3560 and 3750 families. Untested on hardware. |
| Network binder | Implemented: PDF or web page with diagram, port maps, port lists, cable labels and change history. Can be rewritten after every reading. |
| Port bundles | Implemented in simulation for Cisco IOS/IOS-XE, NX-OS and Arista EOS: make, change, take apart and undo. Untested on hardware. Other brands are not covered. |
| Command libraries and other device types | Engine and twelve libraries implemented: HPE/H3C Comware, HP ProCurve/ArubaOS-Switch, Huawei S-series, Ruckus/Brocade FastIron, Cisco Small Business and PLANET GS-5220 switches, Cisco AireOS wireless controllers, APC rack PDUs, APC and CyberPower battery backups, Opengear and Lantronix SLC console servers. User libraries load from the data folder. Simulated only, except that reading the PLANET library was checked against a capture from a real GS-5220-16S8C. |
| Routers and firewalls over the console cable | Implemented for IOS/IOS-XE, Cisco ASA, FortiOS 7, Junos and RouterOS 7, with view-only PAN-OS, Check Point Gaia and SonicOS. Tested against scripted consoles only. Ports can be turned on and off, and Cisco IOS and ASA configuration saved to startup. Neighbors remain future work. |
| Unknown devices, cables and stopped ports | An unknown device can be asked read-only questions, with a report the user saves and shares. A console cable without a working driver is named on the start page. Cisco IOS ports stopped by an error show the reason. Tested in simulation only. |
| 6 — Network services | Initial coverage: IOS/IOS-XE DNS, NTP, DHCP pools, IPv6 addresses/static routes, existing SVI IPv4 and new single-interface OSPFv2; Junos DNS/NTP; RouterOS WireGuard interface/peer/route. Native review, backups and readback implemented. SVI creation, IPsec/OpenVPN, broader routing protocols and service coverage on other platforms remain future work. |

Saved SSH credentials are associated with a profile. Changing its platform, host, port, username or transport without replacement credentials removes its stored credentials. Stale loaded switch endpoints must be reloaded before connecting. Passwords are not stored in the inventory database; device configuration backups may contain device secrets.
