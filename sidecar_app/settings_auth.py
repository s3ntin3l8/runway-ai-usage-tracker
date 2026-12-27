"""Who may use the tray's loopback settings server.

Every local user can reach 127.0.0.1 and forge Host and Origin, so the server
also needs a secret only the tray's user has. The tray opens a URL carrying a
per-run *launch* token, which the server swaps for a cookie holding a different
*session* token and redirects to the URL without it.

Linux shows the command line of the browser launcher, and so the launch token,
to every user. There the swap is also refused unless the connecting socket
belongs to the user running the tray.
"""

import hmac
import os
import secrets
import socket
import sys

LAUNCH_PARAM = "token"
_PROC_TABLES = ("/proc/net/tcp", "/proc/net/tcp6")


def matches(given: str, expected: str) -> bool:
    """Constant-time comparison; an unset *expected* matches nothing."""
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _proc_address(host: str, port: int) -> str:
    word = int.from_bytes(socket.inet_aton(host), sys.byteorder)
    return f"{word:08X}:{port:04X}"


def peer_is_own_user(peer: tuple[str, int], local: tuple[str, int]) -> bool:
    """Whether the loopback connection from *peer* was opened by this user.

    Only Linux can tell, from the socket table. Elsewhere, and if the table
    cannot be read at all, this returns True. A connection missing from a
    readable table is refused.
    """
    if not sys.platform.startswith("linux"):
        return True
    client = _proc_address(*peer)
    server = _proc_address(*local)
    readable = False
    for table in _PROC_TABLES:
        try:
            with open(table, encoding="ascii") as fh:
                rows = fh.readlines()[1:]
        except OSError:
            continue
        readable = True
        for row in rows:
            fields = row.split()
            # IPv4-mapped entries in tcp6 end in the same "address:port".
            if len(fields) > 7 and fields[1].endswith(client) and fields[2].endswith(server):
                return fields[7] == str(os.getuid())
    return not readable


class SettingsAuth:
    """The secrets of one tray run."""

    def __init__(self) -> None:
        self.launch_token = secrets.token_urlsafe(32)
        self.session_token = secrets.token_urlsafe(32)

    @staticmethod
    def cookie_name(port: int) -> str:
        # Cookies are not scoped by port, so two trays must not share a name.
        return f"runway_sidecar_{port}"

    def session_cookie(self, port: int) -> str:
        return f"{self.cookie_name(port)}={self.session_token}; Path=/; HttpOnly; SameSite=Strict"

    def has_session(self, cookie_header: str, port: int) -> bool:
        # Parsed by hand: SimpleCookie drops the whole header if any other
        # loopback app has left a cookie it dislikes.
        name = self.cookie_name(port)
        for part in cookie_header.split(";"):
            key, _, value = part.strip().partition("=")
            if key == name and matches(value, self.session_token):
                return True
        return False
