# Homeassistant-Tree-Painter

## What it does

A painting canvas shows the tree unrolled: the left and right edges wrap around, and the bottom of the canvas is the bottom of the tree. White dots mark where your 350 pixels sit on it.
You paint with your finger on your phone. It has a colour picker, brush size, eraser, clear, and a Live toggle that stops streaming so WLED goes back to its own effects.
The service sends the pixels to WLED at 30 fps over DDP or sACN, set in the add-on options.

## Install

Copy the tree_painter folder into the /addons share of Home Assistant, for example with the Samba add-on.
In Settings → Add-ons → Add-on Store, choose ⋮ → Check for updates. It appears under Local add-ons.
Install it, open its Configuration tab and set wled_host to your WLED IP. The defaults are 350 pixels and 12 turns.
Start it and open Tree Painter in the sidebar.

## WLED side

For DDP, you don't need to change anything.
For sACN, enable E1.31 in WLED's Sync settings. Set the start universe to 1 and the mode to Multiple RGB.
