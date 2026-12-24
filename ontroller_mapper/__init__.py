"""ONTROLLER mapper: reads the DAO ONTROLLER in its stock WINUSB mode and turns
buttons and the lever into keyboard / mouse input on Windows.

The controller firmware and the vendor options tool are never modified: the
mapper only reads the controller's input endpoint (0x84).
"""

__version__ = "1.0.2"
