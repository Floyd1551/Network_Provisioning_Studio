# How to use Network Provisioning Studio

This guide takes you from a console cable to a working, saved change. You do not need to know any commands. The numbers in the text match the pink circles in each picture.

The pictures come from version 1.0 RC7 connected to a simulated switch. Your device will show its own name, ports and colors.

**Before you use this on real equipment:** this is a pre-release. Use a device that nobody depends on, get permission if it is not yours, and keep a copy of its configuration outside the app.

## Contents

1. [What you need](#1-what-you-need)
2. [Install the app](#2-install-the-app)
3. [Connect to a device](#3-connect-to-a-device)
4. [Read the front panel](#4-read-the-front-panel)
5. [Change a port](#5-change-a-port)
6. [Keep it or undo it](#6-keep-it-or-undo-it)
7. [Set up a new or erased switch](#7-set-up-a-new-or-erased-switch)
8. [Plan your network](#8-plan-your-network)
9. [Find old changes and backups](#9-find-old-changes-and-backups)
10. [Check, test, replace and rescue](#10-check-test-replace-and-rescue)
11. [Fix common problems](#11-fix-common-problems)
12. [Report a problem](#12-report-a-problem)
13. [Checklist for a first test](#13-checklist-for-a-first-test)
14. [Words you will meet](#14-words-you-will-meet)

## 1. What you need

- A Windows 11 or Windows 10 computer, 64-bit.
- A console cable that fits your device, usually USB on one end and a network-style plug on the other.
- The driver for that cable. Windows often installs it by itself. If not, get it from the cable's maker.
- The login for the device, unless it is new or erased.

The cable goes into the port marked **Console** on the device. That is not one of the ordinary network ports, even though the plug may fit both.

## 2. Install the app

1. Open the [download page for version 1.0 RC7](https://github.com/Floyd1551/Network_Provisioning_Studio/releases/tag/v1.0.0-rc7).
2. Under **Assets**, download `NetworkProvisioningStudio-1.0.0rc7-Setup-x64.exe` and run it.
3. Windows may warn about an unknown publisher, because the installer is not signed. Continue only if you downloaded it from the page above. On a work computer, ask your IT department first.
4. Open **Network Provisioning Studio** from the Start menu.

You do not need administrator rights. If you cannot install apps, download the ZIP file instead, extract all of it, and run `NetworkProvisioningStudio.exe`.

## 3. Connect to a device

![The start page, waiting for a console cable](images/how-to/start.png)

1. Turn the device on and wait until it has started. Plug in the console cable (1). The app finds the speed, brand and model by itself. This can take a minute.
2. If nothing happens, choose the port yourself (2), or open **Connection settings** (3). See [Fix common problems](#11-fix-common-problems).

**Connecting only reads from the device. It does not change its configuration.**

If the device is protected, it asks for a login:

![The login window](images/how-to/login.png)

1. Type the username and password (1). Some Cisco devices also need an enable password. You can leave it empty and the app asks later if it is needed.
2. To save the login, check **Remember this login** and give it a name (2). It is kept in Windows Credential Manager.
3. Choose **Log in** (3).

Routers and firewalls connect the same way, but open on the **Routers** page.

## 4. Read the front panel

![A connected switch with its ports](images/how-to/device.png)

1. The name of the device, with its model and software version below it.
2. The ports, laid out like the front of the switch. The number inside a port is its VLAN.
3. What the colors and signs mean. A green bar means that something is connected and working. **T** is a trunk, which usually leads to another switch or a router. **!** means that the switch stopped the port because of an error.
4. Search for a port, a description, or the address of a device that is plugged in.
5. The three steps of every change. Section 5 uses them.

Click a port to see more:

![Details of one port](images/how-to/port.png)

1. The settings of the port, and on the right what is connected to it.
2. The button to change it. **Test port** below it checks the link, see [section 10](#10-check-test-replace-and-rescue).

To select several ports, hold **Ctrl** while you click, or drag across them.

## 5. Change a port

A change goes through three steps: it is **staged** in the app, then **running** on the device, then **in memory** for good. Nothing is sent until you approve it.

**Step 1: choose the new settings.** Click a port and choose **Configure port**.

![The window for changing a port](images/how-to/configure.png)

1. Check the box of each setting you want to change (1). Everything you leave unchecked stays as it is.
2. Type or choose the new value (2).
3. Choose **Stage changes** (3).

For your first try, change only the **Description** of a port that nothing is plugged into. It is a label and does not affect the network.

**Step 2: check what is waiting.**

![A staged change](images/how-to/staged.png)

1. **Staged** shows how much is waiting (1). The changed port has a `*` next to its number. You can stage more changes first.
2. Choose **Review and apply** (2) to go on.
3. Or choose **Discard changes** (3) to forget it all.

**Step 3: review and apply.**

![The review window with the exact commands](images/how-to/review.png)

1. These are the exact commands (1). **What changes** shows the difference with the current settings.
2. Check that this is the right device, then check the box (2).
3. Choose **Apply and verify** (3). The app makes a backup, sends the commands, and reads the device again to see that it worked.

**Stop if you see a warning like this one:**

![A warning about a link to another switch](images/how-to/warning.png)

It means that the change could cut off other equipment, or your own connection. Choose **Cancel** if you are not sure. The app can only warn about what it can see, so no warning does not mean no risk.

### Bundle ports

Several cables between two switches can work as one faster link. Select the ports, choose **Bundle ports**, then review and apply as above. Set up the same bundle on the other switch too. This works on Cisco IOS, NX-OS and Arista EOS.

### Add a VLAN

A VLAN is a separate network on the same switch, for example one for guests. Choose **Create or rename VLAN** above the ports, type a number and a name, then review and apply it as above. After that, change the **Access VLAN** of the ports that should use it.

## 6. Keep it or undo it

After you apply a change, it is on trial:

![A change on trial](images/how-to/trial.png)

1. The device uses the new settings now, but a reboot undoes them (1). Check that everything still works.
2. Not happy? Choose **Undo last change** (2). You see the commands first, as before.
3. Happy? Choose **Write to memory** (3) and confirm.

**Write to memory keeps everything the device is running**, including changes that somebody made outside this app.

![A change written to memory](images/how-to/saved.png)

When **In memory** is marked (1), your settings survive a reboot.

Undo works for ports, VLANs and bundles on switches. Routers, firewalls and first-time setup have backups, but no undo. Juniper switches keep every change at once, so they skip the last step.

## 7. Set up a new or erased switch

This works for **Cisco IOS and IOS-XE switches over the console cable**. A new or erased switch first offers its own setup questions:

![The message for a device without a configuration](images/how-to/new_device.png)

Choose **Skip its questions** (1). When the ports appear, choose **First-time setup** above them.

![The first-time setup window](images/how-to/setup.png)

1. Give the switch a name (1), such as `Office-SW1`.
2. Choose a username and a password (2). **Write them down.** The app does not store them.
3. Type an address for the switch (3), such as `192.168.1.2/24`, and the address of your router as the gateway. Pick an address that nothing else uses. Or let your router choose one.
4. Leave this on to log in later over the network (4).
5. Choose **Review commands** (5), check them, and apply them. On older switches this can take a few minutes.

![The first-time setup commands with the password hidden](images/how-to/setup_review.png)

The password is hidden in the review. When it is done, check that everything works and choose **Write to memory**. Otherwise the setup is gone after a reboot.

Some newer switches insist on an enable password first. The app then tells you to use **Raw console**, where you type directly to the switch.

## 8. Plan your network

Choose **Plan** in the side menu.

![The network plan](images/how-to/plan.png)

Devices that you connect to are added by themselves, together with neighbors that announce themselves. Solid boxes were found. Dashed boxes are planned or added by you.

1. **Add device** for things the app cannot find, such as computers, printers and most home routers.
2. **Connect two** to draw a cable between devices.
3. **Tidy up** to arrange everything. You can also drag devices.
4. Details of the selected device, your address plan, and **Checks**, which looks for mistakes such as two devices with one address.
5. Save the diagram as a picture. **Save list** makes a spreadsheet of your equipment.

![The address plan](images/how-to/addresses.png)

In **Address plan** you give each separate network its own number and range (1). With a switch connected, you can stage the missing VLANs on it (2), then review and apply them as usual.

The plan is a drawing. Changing it does not change your network.

## 9. Find old changes and backups

Choose **History** in the side menu.

![The history page](images/how-to/history.png)

1. Every change, newest first. Click one.
2. The commands that were sent.
3. Undo that change, with a review first. If it cannot be undone, the app says why.
4. Open the folder with the backup from before the change.

If you undo a change that was already written to memory, choose **Write to memory** again afterwards.

**Backups can contain passwords.** Do not email them or post them online.

## 10. Check, test, replace and rescue

The first three are under **Tools** (1), above the ports.

![The Tools button](images/how-to/tools.png)

### Health check

Choose **Tools**, then **Health check**. It looks for risky or wasteful settings and explains each one in plain words.

![The health check](images/how-to/health.png)

Click a finding to read about it. If there is a safe fix, choose **Stage this fix** (1). It waits with your other changes until you review and apply it.

### Find and test

Choose **Tools**, then **Find and test**. On the **Find** page you can:

- **Find a cable.** Choose **Start watching**, then unplug the cable. The port that loses its link is named.
- **Find a device.** Type its name, IP address or MAC address.

On the **Port and cable** page, **Test port** counts damaged frames for 10 seconds and only reads. **Test cable** looks for broken wires and can interrupt the link for a few seconds, so the app asks first.

![The health of the SFP modules](images/how-to/sfp.png)

1. **SFP modules** checks every module in the switch (1).
2. Click a module to see what is wrong and what to do (2). A module that reports nothing is shown as **Not known**, which is common.

The port, cable and SFP tests work on Cisco IOS and IOS-XE.

### Replace a switch

This gives a new switch the ports, VLANs and bundles of an old one, also from another brand. The app must have read the old switch before, with this version. The old switch does not have to work any more.

![Replacing a switch](images/how-to/replace.png)

1. Connect to the **new** switch, choose **Tools**, then **Replace a switch**, and pick the old one (1).
2. Check where each cable goes, and change it if needed (2). **Save cable list** gives you a list for moving the cables.
3. Read what cannot be moved (3).
4. Choose **Stage these settings** (4), then review and apply.
5. Unplug the old switch, then use **First-time setup** for the name, address and login. Two devices with the same address disturb each other.

### Rescue a locked switch

For a used **Cisco Catalyst 2960, 3560 or 3750** with a password nobody knows. Only do this on a switch that is yours, or when its owner asked you to. The network behind it stops for about 15 minutes, and it does not work on switches in a stack.

![Rescuing a locked switch](images/how-to/rescue.png)

1. Choose **Rescue a locked switch** on the start page.
2. Keep the old settings and add a new login, or start fresh (1).
3. Confirm that you may do this (2), then choose **Start** (3).
4. Follow the steps on the screen. You unplug the power, hold the **Mode** button and plug the power back in.

The old configuration is renamed, not deleted. If the previous owner turned password recovery off, the switch can only erase itself. The app asks before that happens.

### Print a network binder

Choose **Plan** in the side menu, then **Network binder**, for a document with port maps, cable labels, a diagram and the change history. See [health check and binder](HEALTH_CHECK_AND_BINDER.md).

## 11. Fix common problems

![The connection settings](images/how-to/settings.png)

**Connection settings** at the top right has the port (1), speed (2), device type (3), **Connect** (4), automatic connection (5) and **Raw console** (6), which is a plain terminal.

| What you see | What to do |
| --- | --- |
| No COM ports detected | Unplug the cable and plug it in again. Look in Windows Device Manager under **Ports (COM & LPT)**. If the cable is not there, install its driver. |
| Your cable needs a driver | Windows sees the cable but cannot use it. Choose **Open Device Manager**, right-click the item with the yellow mark and choose **Update driver**. If that finds nothing, install the driver from the address shown. |
| No device answering | Check that the device is on and has finished starting, and that the cable is in the **Console** port. The app tries again every 15 seconds. |
| The port is in use by another program | Close other terminal programs, such as PuTTY. |
| The wrong device type, or a failed connection | Choose the port, speed and device type yourself, then **Connect**. Many devices use 9600. |
| Device not supported yet | The app does not know this brand. **Open live terminal** lets you type commands yourself. To help add the brand, choose **Collect details**: the app asks read-only questions and shows you the answers. Check them for passwords, type the exact model at the top, save the file and share it with the developers. |
| The switch has a web page but no Console port | It may have no command line at all. This app works only with devices that have one. |
| A port is stopped by an error | Select the port. On Cisco switches, **Why** gives the reason and what to do. |
| The login is refused | Check the username, the password and Caps Lock. If nobody knows the password of a used Cisco Catalyst, see [Rescue a locked switch](#rescue-a-locked-switch). For other devices, the maker's manual explains how to recover or erase them. |
| The device wants a new password | Open **Raw console**, set the password there, then reconnect. |
| A change failed | Part of it may have been applied. Choose **Refresh** and compare the settings with what you wanted. The backup is under **History**. |
| The app could not confirm that it was saved | Do not reboot the device yet. Report the problem with the exact brand, model and software version. |
| You lost the network connection | Use the console cable. It does not depend on the network. If the change was not written to memory, restarting the device brings back the old settings. |

## 12. Report a problem

Choose **Report a problem** at the bottom of the side menu.

![The problem report window](images/how-to/report.png)

1. Write what you did and what happened under **What happened**. Read the rest (1). The app removes the passwords it recognizes, but names, usernames and addresses are still there. Delete what you do not want to share.
2. Choose **Save report** (2). The app does not send it. You decide who gets it.

For equipment at work, give the report to the person who runs the test with you. Do not post it in public.

## 13. Checklist for a first test

Use a device that nobody depends on.

- [ ] I have permission, and a copy of the configuration outside the app.
- [ ] Brand, exact model and software version: ______________________
- [ ] The app connected by itself when I plugged in the cable.
- [ ] The model, ports, VLANs and neighbors match the real device.
- [ ] I changed the description of an unused port, and it was applied.
- [ ] **Undo last change** put the old description back.
- [ ] I changed it again and chose **Write to memory**.
- [ ] I restarted the device, and the new description was still there.
- [ ] Anything odd is in a saved problem report.

## 14. Words you will meet

| Word | Meaning |
| --- | --- |
| Console port | A port for setting up the device directly with a cable, without a network. |
| VLAN | A separate network on the same switch, with its own number. |
| Access port | A port for one device in one VLAN, such as a computer or printer. |
| Trunk | A port that carries several VLANs, usually to another switch, a router or an access point. |
| PoE | Power over the network cable, for phones, cameras and access points. |
| Bundle | Several cables between two devices that work as one link. |
| SFP module | A small plug-in part that connects a fiber or a fast copper cable. |
| Neighbor | Equipment that announces itself on a port. |
| Gateway | The address of your router. |
| SSH | A protected way to log in over the network. |
| Enable password | An extra password on some Cisco devices, needed for changes. |

More detail: [the change workflow](CHANGE_WORKFLOW.md), [find, replace and rescue](FIND_REPLACE_RESCUE.md), [supported platforms](SUPPORTED_PLATFORMS.md).
