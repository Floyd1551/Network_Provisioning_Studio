# Command libraries

A command library is one `.toml` file that teaches the app a device family: how its prompt looks, how to recognize it, what to read, and which commands make changes. No program change is needed.

Built-in libraries are in `src/switch_configurator/libraries`. Put your own in `%LOCALAPPDATA%\VisualSwitchConfigurator\libraries` and restart the app. A file that breaks a rule is skipped and the reason is shown. Your files cannot replace a built-in library.

Start by copying `apc_rpdu.toml` (equipment) or `hpe_comware.toml` (a switch) and changing its `id`.

| Entry | Meaning |
| --- | --- |
| `kind` | `switch` uses the front panel. `wireless`, `power`, `console` and `other` use cards and actions. |
| `prompt` | `hash` (`NAME#`), `angle` (`<NAME>`), `paren` (`(NAME) >`) `apc` (`apc>`), `cyberpower` (`CyberPower >`), `bracket` (`[NAME]>`) or `shell` (a Linux `$` or `#`). Another prompt style needs a program change. |
| `identify`, `fingerprint` | The command sent first, and a pattern found only in this family's answer. |
| `setup` | Commands that turn paging off. Nothing else is accepted. |
| `error` | A pattern that means the device refused a command. |
| `facts`, `tables` | Read commands and patterns. Named groups such as `(?P<state>On\|Off)` become a table's columns. |
| `actions` | Commands for selected rows, using columns such as `{number}`. `prove` and `becomes` name the state that shows it worked. |
| `[switch]` | Commands and patterns for ports and VLANs, and the commands for each kind of change. |

**Safety rules**

- Read commands must start with `show`, `display`, `about`, `prodInfo`, `olStatus`, `phReading`, `devReading`, `detstatus` or `upsabout`, and cannot contain `|`, `>` or `;`. A few others, such as `config -g config.ports` and `ups info show`, are permitted only in that exact form.
- Change commands are always shown for approval before they are sent. A library still decides what those commands are, so only use files you trust.
- Do not use an action whose command asks a yes/no question. The app does not answer it, and the action will fail.

**More options for equipment**

| Entry | Meaning |
| --- | --- |
| `record`, `fields` | For entries that span several lines. `record` captures which entry a line belongs to; each field has its own pattern. See `opengear.toml`. |
| `many = true` | Several entries share one line. |
| `more`, `fields` | A command that reads one entry's settings when the user chooses **Read settings**. See `lantronix_slc.toml`. |
| `choices` | The only values an action accepts, shown as a list. |
| `table = ""` | An action for the whole device. `prove` then names a fact. |
| `"{value}"` | A value inside double quotes in the command may contain spaces. |
| `hide` | A pattern for secrets. Everything after its one group is replaced with `(hidden)` before it is shown or stored. |

**Switches that list ports under VLANs**

Some brands write `vlan 10` and then `untagged 1-12`, instead of naming the VLAN on each port. Add a `[switch.members]` section for these; `hp_procurve.toml` is the example. Other useful `[switch]` entries:

| Entry | Meaning |
| --- | --- |
| `unlisted = true` | Ports with default settings are missing from the configuration, so take the port list from the status table. |
| `trunk_edits = false` | Show trunk ports but do not let them be edited. |
| `default_mode` | The mode to assume when a port does not state one. `dynamic auto` means "not known"; the user must then choose. |
| `other_state` | The state to use when the status column holds none of the words in `[switch.states]`, such as a speed. |
| `address_row` | Pattern for one learned address. Needed where ports are plain numbers. |
| `neighbor_table = "ruled"` | The neighbor table has a line of dashes marking its columns. |
| `leave_access`, `leave_trunk` | Commands to send before a port changes mode. |

**Power, speed, edge ports and voice**

Each `[switch.settings.NAME]` section adds one setting: `poe`, `speed`, `duplex`, `link`, `portfast`, `bpduguard` or `voice_vlan`. `link` is for brands that set speed and duplex together.

| Entry | Meaning |
| --- | --- |
| `write` | The commands for each value. Only the values listed here are offered. |
| `read` | The pattern that shows each value in the configuration. |
| `default` | The value when no pattern matches. |
| `where = "global"` | The commands are outside the port's section. They use `{port}`, and the pattern names its ports in a group called `ports`. |
| `speeds` | For `link`, the fixed speeds it accepts. |

`poe` also needs `[switch.power]`: the `command` that shows the power table, a `row` pattern with `port` and `state`, and `on`, the state that means power is allowed. Ports missing from that table cannot have PoE changed.

**Different software versions**

`[[switch.versions]]` changes any of the entries above from a given software version. The newest one the device has reached is used. See `cisco_smb.toml`.

| Entry | Meaning |
| --- | --- |
| `from` | The first software version it applies to, such as `"08.0.80"`. |
| `allow_add`, `allow_remove` | Under `write`: change a trunk's VLANs one by one instead of replacing the list. |
| `tagged_only = true` | Allowed VLANs must leave out the native VLAN. |

**Writing to memory**

A `[switch.save]` section adds **Write to memory**. Give it `confirmed`, `check` or both, so that the app can prove the save worked.

| Entry | Meaning |
| --- | --- |
| `command` | The command that saves the running configuration. |
| `question` | Pattern for the one yes/no question it may ask. The app answers `y` once, because the user has already agreed to the save. Write flags inside a group, such as `(?i:overwrite)`. |
| `confirmed` | Pattern in the answer that proves it was saved. |
| `check` | A read command. Its output is compared with the running configuration. |
| `same` | Look for this pattern in the output of `check` instead of comparing. |

**Current switch libraries**

| Family | Port and access VLAN changes | Trunk changes |
| --- | --- | --- |
| HPE / H3C Comware 5 and 7 | Yes | Yes |
| HP ProCurve / ArubaOS-Switch | Yes | Yes |
| Huawei S-series, VRP 5 | Yes | Yes |
| Ruckus / Brocade FastIron | Yes | From 08.0.80. Older versions are view only |
| Cisco Small Business (300, 350, 500, 550, CBS) | Yes | Yes. Firmware 1.x and 2.x follow different rules |
| PLANET GS-5220 series | Yes | Yes |

**Current equipment libraries**

| Family | Shows | Changes |
| --- | --- | --- |
| Cisco AireOS wireless controllers | Access points, wireless networks, ports | Turn a network on or off; rename an access point. Not saved to startup. |
| APC rack PDUs (AP8xxx firmware) | Outlets, load by phase, total power | Turn outlets on, off, or restart them |

| APC battery backups (network cards) | Status, battery, load, model details | Name, location, self-test |
| CyberPower battery backups (RMCARD205/305) | Battery, input, output, model details | Name, location, battery test |
| Opengear console servers (ACM7000, CM7100, IM7200 and older) | Serial ports and their settings | Port name, speed, data bits, stop bits |
| Lantronix SLC console servers | Serial ports; each port's settings when asked for | Port name, speed, data bits, parity, stop bits, flow control |

All connect by console cable only and are untested on hardware. Turning off a UPS is left out on purpose. Opengear OM1200, OM2200 and CM8100 are not covered. Catalyst 9800 wireless controllers run IOS-XE and are not covered.
