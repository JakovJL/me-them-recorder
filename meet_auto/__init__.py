"""Google Meet auto-record: notice a browser Meet call on this computer.

No network and no Google account: the browser's microphone use comes from the
Windows privacy store (``presence``), the meeting's link code and name from the
browser window (``identify``), and every decision from the pure ``controller``.
The bridge mixin ``gui.webapi.meet_auto`` runs the watch thread.
"""
