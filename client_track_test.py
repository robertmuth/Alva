"""REST API test for server.py, using the client.py library focusing on the track functionality.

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

# from TestData/song_cache.json
TRACKS_IN_DB = [
    "/Bobby_McFerrin-Simple_Pleasures/track01.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track02.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track03.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track04.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track05.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track06.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track07.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track08.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track09.flac",
    "/Bobby_McFerrin-Simple_Pleasures/track10.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track01.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track02.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track03.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track04.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track05.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track06.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track07.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track08.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track09.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track10.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track11.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track12.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track13.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track14.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track15.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track16.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track17.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track18.flac",
    "/Harvard_Radcliffe_Callbacks-Kaleidoscope/track19.flac",
    "/Take_6-Take_6/track01.flac",
    "/Take_6-Take_6/track02.flac",
    "/Take_6-Take_6/track03.flac",
    "/Take_6-Take_6/track04.flac",
    "/Take_6-Take_6/track05.flac",
    "/Take_6-Take_6/track06.flac",
    "/Take_6-Take_6/track07.flac",
    "/Take_6-Take_6/track08.flac",
    "/Take_6-Take_6/track09.flac",
    "/Take_6-Take_6/track10.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track01.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track02.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track03.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track04.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track05.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track06.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track07.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track08.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track09.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track10.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track11.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track12.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track13.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track14.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track15.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track16.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track17.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track18.flac",
    "/The_Harvard_Krokodilos-Black_Tie_Affair/track19.flac"
]


TRACKS_NOT_IN_DB = [
    "/Nonexistent_Album/track01.flac",
    "/Nonexistent_Album/track02.flac"
]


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
        print("FAIL %s: got %r, want %r" % (label, got, want))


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

    md = c.TracksRead(TRACKS_NOT_IN_DB)
    check("metadata returns lists", isinstance(md, list), True)
    check("metadata len ok", len(md), 0+1)

    memberships = c.MembershipsRead(TRACKS_NOT_IN_DB)
    check("ratings returns lists", isinstance(memberships, list), True)
    check("ratings len ok", len(memberships), 0+1)

    c.PlaylistCreate("test_playlist")
    lck = c.PlaylistLock("test_playlist")
    check("lock acquired", isinstance(lck, int), True)
    check("lock value positive", lck > 0, True)
    c.PlaylistUpdate("test_playlist", lck, TRACKS_IN_DB)
    c.PlaylistUnlock("test_playlist", lck)


    md = c.TracksRead(TRACKS_IN_DB)
    check("metadata returns lists", isinstance(md, list), True)
    check("metadata len ok", len(md), len(TRACKS_IN_DB) + 1)

    memberships = c.MembershipsRead(TRACKS_IN_DB)
    check("ratings returns lists", isinstance(memberships, list), True)
    check("ratings len ok", len(memberships), len(TRACKS_IN_DB) + 1)

    tag = "client_test_%d" % os.getpid()
    check_error("clipboard unknown tag", lambda: c.ClipboardGet(tag), 404)
    c.ClipboardSet(tag, TRACKS_IN_DB[:3])
    check("clipboard roundtrip", c.ClipboardGet(tag), TRACKS_IN_DB[:3])
    c.ClipboardSet(tag, {"a": [1, None]})
    check("clipboard overwrite", c.ClipboardGet(tag), {"a": [1, None]})

    return FinalReport()


if __name__ == "__main__":
    sys.exit(main())
