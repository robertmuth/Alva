"""Client library for the playlist/track metadata server (server.py).

Usage:
    import client
    c = client.connect("127.0.0.1:5000")
    lock_no = c.lock("rock")
    c.update("rock", lock_no, ["a.mp3", "b.flac"])
    c.unlock("rock", lock_no)
"""

import json
from typing import Any
import urllib.error
import urllib.parse
import urllib.request


class ClientError(Exception):
    """Raised when the server returns an error status."""

    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


class Client:
    """One member function per route in server.py."""

    def __init__(self, host_port: str, timeout: float = 30.0):
        if not host_port.startswith("http"):
            host_port = "http://" + host_port
        self._base = host_port.rstrip("/")
        self._timeout = timeout

    def _request(self, method: str, path: str, body=None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self._base + path, data=data,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            payload = e.read().decode("utf-8")
            try:
                message = json.loads(payload).get("error", payload)
            except json.JSONDecodeError:
                message = payload
            raise ClientError(e.code, message) from e

    @staticmethod
    def _pid(pid: str) -> str:
        return urllib.parse.quote(pid, safe="")

    # /epochs
    def Epochs(self):
        return self._request("GET", "/epochs")

    # /playlists/list
    def PlaylistsList(self) -> list[list[Any]]:
        """Return [name, track count, missing count, duration seconds, bytes] rows."""
        return self._request("GET", "/playlists/list")

    # /playlist/create/<PID>
    def PlaylistCreate(self, pid: str):
        return self._request("POST", "/playlist/create/" + self._pid(pid))

    # /playlist/read/<PID>
    def PlaylistRead(self, pid: str) -> list[str]:
        return self._request("GET", "/playlist/read/" + self._pid(pid))

    def PlaylistRename(self, pid: str, new_name: str):
        return self._request("POST", "/playlist/rename/" + self._pid(pid), new_name)

    # /playlist/update/<PID>/<n>
    def PlaylistUpdate(self, pid: str, n: int, files: list[str]):
        return self._request("POST", f"/playlist/update/{self._pid(pid)}/{n}",
                             files)

    # /playlist/delete/<PID>
    def PlaylistDelete(self, pid: str):
        return self._request("DELETE", "/playlist/delete/" + self._pid(pid))

    # /playlist/lock/<PID>
    def PlaylistLock(self, pid: str) -> int:
        return self._request("GET", "/playlist/lock/" + self._pid(pid))

    # /playlist/unlock/<PID>/<n>
    def PlaylistUnlock(self, pid: str, n: int):
        return self._request("GET", f"/playlist/unlock/{self._pid(pid)}/{n}")

    # /playlist/steallock/<PID>
    def PlaylistStealLock(self, pid: str) -> int:
        return self._request("GET", "/playlist/steallock/" + self._pid(pid))

    # /tracks/read
    def TracksRead(self, tracks: list[str]):
        """Returns [metadata_list] for the given tracks."""
        return self._request("POST", "/tracks/read", tracks)

    # /tracks/delete
    def TracksDelete(self, tracks: list[str]):
        """Deletes the given tracks."""
        return self._request("DELETE", "/tracks/delete", tracks)

    # /tracks/readuncached
    def TracksReadUncached(self, tracks: list[str]):
        """Returns [metadata_list] for the given tracks, updating the cache."""
        return self._request("POST", "/tracks/readuncached", tracks)

    # /memberships/read
    def MembershipsRead(self, tracks: list[str]):
        """Returns [membership_list] for the given tracks."""
        return self._request("POST", "/memberships/read", tracks)

    def LayoutsRead(self) -> dict[str, list[list[str | int]]]:
        """Return all layouts and their column definitions."""
        return self._request("GET", "/layouts/read")

    def LayoutUpdate(self, name: str, columns: list[tuple[str, int]]) -> dict[str, str]:
        """Create or update a named layout."""
        return self._request("POST", "/layout/update/" + self._pid(name), columns)

    def QueriesRead(self) -> list[str]:
        """Return all saved queries."""
        return self._request("GET", "/queries/read")

    def QueryAdd(self, query: str) -> dict[str, str]:
        """Move a query to the end of the saved queries."""
        return self._request("POST", "/query/add/" + self._pid(query))

    def QueryDelete(self, query: str) -> dict[str, str]:
        """Remove a query from the saved queries."""
        return self._request("DELETE", "/query/delete/" + self._pid(query))

    # /clipboard/get/<tag>
    def ClipboardGet(self, tag: str):
        """Returns the JSON value stored under tag (404 if never set)."""
        return self._request("GET", "/clipboard/get/" + self._pid(tag))

    # /clipboard/set/<tag>
    def ClipboardSet(self, tag: str, value):
        """Stores a JSON-serializable value under tag."""
        return self._request("POST", "/clipboard/set/" + self._pid(tag), value)

    # /refresh/tracks
    def RefreshTracks(self):
        """Refresh the track information on the server."""
        return self._request("POST", "/refresh/tracks")

def connect(host_port: str, timeout: float = 30.0) -> Client:
    """Establish a connection to the server at 'host:port'."""
    client = Client(host_port, timeout)
    # Cheap round trip that fails fast if the server is unreachable.
    client.PlaylistsList()
    return client
