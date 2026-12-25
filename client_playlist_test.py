"""REST API test for server.py, using the client.py library focusing on the playlist functionality.

Takes a host:port string identifying a running server and exercises
all of its routes through client.Client. Uses a unique playlist name
and deletes it when done, so existing playlists are not touched.

Usage: python3 client_test.py 127.0.0.1:5000
"""

import os
import sys

import client

gFailures = 0
gChecks = 0

# Unique playlist id for this test run.
PLID = "client_test_%d" % os.getpid()


def FinalReport() -> int:
    global gFailures, gChecks
    if gFailures:
        print(f"\033[7m{gChecks} checks, {gFailures} failures\033[0m")
        return 1

    print(f"{gChecks} checks, {gFailures} failures")
    return 0


def check(label: str, got, want) -> None:
    global gFailures, gChecks
    gChecks += 1
    if got == want:
        print("PASS %s" % label)
    else:
        gFailures += 1
        # \033[7m inverts the colors, \033[0m resets.
        print("\033[7mFAIL %s: got %r, want %r\033[0m" % (label, got, want))


def check_error(label: str, fn, status: int) -> None:
    """Check that fn() raises a ClientError with the given status."""
    try:
        fn()
    except client.ClientError as e:
        check(label, e.status, status)
    else:
        check(label, "no error", status)


def main() -> int:
    if len(sys.argv) != 2 or ":" not in sys.argv[1]:
        sys.exit(__doc__)
    c = client.connect(sys.argv[1])

    files = ["song1.mp3", "dir/song2.flac"]

    body = c.PlaylistsList()
    check("list returns array", isinstance(body, list), True)

    check_error("read unknown playlist -> 404",
                lambda: c.PlaylistRead(PLID), 404)

    c.PlaylistCreate(PLID)
    check("create -> ok", True, True)
    check_error("create duplicate -> 409", lambda: c.PlaylistCreate(PLID), 409)

    check("list contains new PLID", len([x for x in c.PlaylistsList() if x[0] == PLID]),
          1)
    check("read new playlist is empty", c.PlaylistRead(PLID), [])

    check("lock -> 1", c.PlaylistLock(PLID), 1)
    check_error("lock when locked -> 409", lambda: c.PlaylistLock(PLID), 409)

    check("steallock when locked -> 2", c.PlaylistStealLock(PLID), 2)

    check_error("update with wrong lock -> 409",
                lambda: c.PlaylistUpdate(PLID, 99, files), 409)
    c.PlaylistUpdate(PLID, 2, files)
    check("update with right lock -> ok", True, True)
    check("read after update", c.PlaylistRead(PLID), files)

    check_error("unlock with wrong lock -> 409",
                lambda: c.PlaylistUnlock(PLID, 1), 409)
    c.PlaylistUnlock(PLID, 2)
    check("unlock with right lock -> ok", True, True)
    check("lock after unlock -> 1", c.PlaylistLock(PLID), 1)
    c.PlaylistUnlock(PLID, 1)
    check("unlock again -> ok", True, True)

    check("steallock when unlocked -> 1", c.PlaylistStealLock(PLID), 1)
    c.PlaylistUnlock(PLID, 1)
    check("unlock after steallock -> ok", True, True)

    c.PlaylistDelete(PLID)
    check("delete -> ok", True, True)
    check_error("delete missing -> 404", lambda: c.PlaylistDelete(PLID), 404)
    check_error("read deleted -> 404", lambda: c.PlaylistRead(PLID), 404)
    check("list without deleted PID", PLID in c.PlaylistsList(), False)

    return FinalReport()


if __name__ == "__main__":
    sys.exit(main())
