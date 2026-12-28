# Command libraries

A command library is one `.toml` file that teaches the app a device family: how its prompt looks, how to recognize it, what to read, and which commands make changes. No program change is needed.

Built-in libraries are in `src/switch_configurator/libraries`. Put your own in `%LOCALAPPDATA%\VisualSwitchConfigurator\libraries` and restart the app. A file that breaks a rule is skipped and the reason is shown. Your files cannot replace a built-in library.

Start by copying `apc_rpdu.toml` (equipment) or `hpe_comware.toml` (a switch) and changing its `id`.

| Entry | Meaning |
| --- | --- |
| `kind` | `switch` uses the front panel. `wireless`, `power`, `console` and `other` use cards and actions. |
| `prompt` | `hash` (`NAME#`), `angle` (`<NAME>`), `paren` (`(NAME) >`) or `apc` (`apc>`). Another prompt style needs a program change. |
| `identify`, `fingerprint` | The command sent first, and a pattern found only in this family's answer. |
| `setup` | Commands that turn paging off. Nothing else is accepted. |
| `error` | A pattern that means the device refused a command. |
| `facts`, `tables` | Read commands and patterns. Named groups such as `(?P<state>On\|Off)` become a table's columns. |
| `actions` | Commands for selected rows, using columns such as `{number}`. `prove` and `becomes` name the state that shows it worked. |
| `[switch]` | Commands and patterns for ports and VLANs, and the commands for each kind of change. |

**Safety rules**

- Read commands must start with `show`, `display`, `about`, `prodInfo`, `olStatus`, `phReading` or `devReading`, and cannot contain `|`, `>` or `;`.
- Change commands are always shown for approval before they are sent. A library still decides what those commands are, so only use files you trust.
- Do not use an action whose command asks a yes/no question. The app does not answer it, and the action will fail.

**Switches that list ports under VLANs**

Some brands write `vlan 10` and then `untagged 1-12`, instead of naming the VLAN on each port. Add a `[switch.members]` section for these; `hp_procurve.toml` is the example. Other useful `[switch]` entries:

| Entry | Meaning |
| --- | --- |
| `unlisted = true` | Ports with default settings are missing from the configuration, so take the port list from the status table. |
| `trunk_edits = false` | Show trunk ports but do not let them be edited. |
| `default_mode` | The mode to assume when a port does not state one. `dynamic auto` means "not known"; the user must then choose. |
| `address_row` | Pattern for one learned address. Needed where ports are plain numbers. |
| `neighbor_table = "ruled"` | The neighbor table has a line of dashes marking its columns. |
| `leave_access`, `leave_trunk` | Commands to send before a port changes mode. |

**Current switch libraries**

| Family | Port and access VLAN changes | Trunk changes |
| --- | --- | --- |
| HPE / H3C Comware 5 and 7 | Yes | Yes |
| HP ProCurve / ArubaOS-Switch | Yes | Yes |
| Huawei S-series, VRP 5 | Yes | Yes |
| Ruckus / Brocade FastIron | Yes | View only: commands changed in 08.0.80 |
| Cisco Small Business (300, 350, 500, 550, CBS) | Yes | View only: defaults and commands differ by model |

**Current equipment libraries**

| Family | Shows | Changes |
| --- | --- | --- |
| Cisco AireOS wireless controllers | Access points, wireless networks, ports | Turn a network on or off; rename an access point. Not saved to startup. |
| APC rack PDUs (AP8xxx firmware) | Outlets, load by phase, total power | Turn outlets on, off, or restart them |

Both connect by console cable only and are untested on hardware. Catalyst 9800 wireless controllers run IOS-XE and are not covered.
