"""The GUI: one page, served to a browser on this machine.

The server answers the page, the worker runs what takes time, and the page
shows what the worker reports. See ADR-0052 for why this is a local web app
and not a window.
"""
