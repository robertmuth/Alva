"""Playlist server.

Flask app that serves m3u playlists, with a simple lock protocol to
protect playlists from concurrent modification. See Server.md.
"""


import argparse
import json
import logging
import datetime
import os
import threading
import flask
#
import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gio, GLib
#
import layout
import metadata
import metadata_cache

app = flask.Flask(__name__)


# Playlist id -> list of filenames (contents of the m3u file).
gPlaylists: dict[str, list[str]] = {}
gTracks: dict[str, list[str]] = {}
gMemberships: dict[str, list[str]] = {}
gLayouts: dict[str, list[tuple[str, int]]] = {}
gQueries: list[str] = []

# Playlist id -> lock number.
gLocks: dict[str, int] = {}

# Clipboard tag -> JSON-encoded string.
gClipboard: dict[str, str] = {}

# Guards mutable state shared by request handlers (Flask's dev server is threaded).
gMutex = threading.Lock()

# Directory containing the .m3u files (no nested directories).
gPlaylistDir = ""

gTracksDir = ""


gMembershipsEpoch = 0
gTracksEpoch = 0


def playlist_path(PLID: str) -> str:
    return os.path.join(gPlaylistDir, PLID + ".m3u")


def read_playlist_file(path: str, path_prefixes: str) -> list[str]:
    """Read an m3u file, returning the list of filenames it contains."""
    files = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                if not line.startswith("/"):
                    line = os.path.abspath(os.path.join(path_prefixes, line))
                files.append(line)
    return files


def write_playlist_file(PLID: str) -> None:
    with open(playlist_path(PLID), "w", encoding="utf-8") as f:
        for name in gPlaylists[PLID]:
            f.write(name + "\n")


def error(message: str, status: int = 400):
    return flask.jsonify({"error": message}), status


def load_playlists(playlist_dir: str) -> dict:
    out = {}
    for name in os.listdir(playlist_dir):
        path = os.path.join(playlist_dir, name)
        if name.endswith(".m3u") and os.path.isfile(path):
            PLID = name[: -len(".m3u")]
            out[PLID] = read_playlist_file(path, playlist_dir)
    return out


def load_tracks(track_dir: str, track_cache: str) -> list:
    all_files = metadata_cache.FindAllTracks([track_dir])
    log.info("Found %d track files in %s", len(all_files), track_dir)
    db = {}
    if track_cache:
        log.info("Loading tracks from cache %s", track_cache)
        try:
            db = metadata.ReadJsonDB(db_json_file)
            logging.info("Read DB with %d entries", len(db))
        except FileNotFoundError:
            logging.info("DB file not found, starting with empty DB")
            db = {}
    if db:
        db = metadata_cache.UpdateMetaDataCache(all_files, db, num_threads=16)
    else:
        db = metadata_cache.BuildMetaDataCache(all_files, num_threads=16)
    return db


def compute_memberships(playlists: dict[str, list[str]], tracks: dict[str, list]) -> dict[str, list[str]]:
    global gMembershipsEpoch
    out: dict[str, list[str]] = {}
    for pl, items in playlists.items():
        for t in items:
            if t not in tracks:
                logging.warning(
                    "Tracks %s in playlist %s not found in track database", t, pl)
            if t not in out:
                out[t] = [pl]
                continue
            r = out[t]
            if pl != r[-1]:
                r.append(pl)
    logging.info("Tracks in playlists: %d", len(out))
    gMembershipsEpoch += 1
    return out

# ----------------------------------------
@app.route("/epochs")
def get_epochs():
    with gMutex:
        return flask.jsonify({
            "memberships": gMembershipsEpoch,
            "tracks": gTracksEpoch,
        })


@app.route("/playlist/lock/<PLID>")
def lock_playlist(PLID: str):
    with gMutex:
        if PLID in gLocks:
            return error(f"playlist {PLID!r} is already locked", 409)
        gLocks[PLID] = 1
        return flask.jsonify(gLocks[PLID])


@app.route("/playlist/unlock/<PLID>/<int:n>")
def unlock_playlist(PLID: str, n: int):
    with gMutex:
        if PLID not in gLocks or gLocks[PLID] != n:
            return error(f"lock mismatch for playlist {PLID!r}", 409)
        del gLocks[PLID]
        return flask.jsonify({"unlocked": PLID})


@app.route("/playlist/steallock/<PLID>")
def steal_lock(PLID: str):
    with gMutex:
        if PLID in gLocks:
            gLocks[PLID] += 1
        else:
            gLocks[PLID] = 1
        return flask.jsonify(gLocks[PLID])


@app.route("/playlist/update/<PLID>/<int:n>", methods=["POST"])
def update_playlist(PLID: str, n: int):
    global gMemberships
    files = flask.request.get_json(silent=True)
    if not isinstance(files, list):
        return error("request body must be a JSON array of files")
    with gMutex:
        if gLocks.get(PLID) != n:
            return error(f"lock mismatch for playlist {PLID!r}", 409)
        gPlaylists[PLID] = files
        write_playlist_file(PLID)
        gMemberships = compute_memberships(gPlaylists, gTracks)
        return flask.jsonify({"updated": PLID, "count": len(files)})


@app.route("/playlist/read/<PLID>")
def read_playlist(PLID: str):
    with gMutex:
        if PLID not in gPlaylists:
            return error(f"unknown playlist {PLID!r}", 404)
        return flask.jsonify(gPlaylists[PLID])


def _is_bad_playlist_name(name: str) -> bool:
    return (not isinstance(name, str) or not name.strip() or name != name.strip()
            or "/" in name or "\x00" in name or name in (".", "..", metadata.PSEUDO_PLAYLIST))


@app.route("/playlist/rename/<PLID>", methods=["POST"])
def rename_playlist(PLID: str):
    global gMemberships
    name = flask.request.get_json(silent=True)
    if _is_bad_playlist_name(name):
        return error("invalid playlist name")
    with gMutex:
        if PLID not in gPlaylists:
            return error(f"unknown playlist {PLID!r}", 404)
        if PLID in gLocks:
            return error(f"playlist {PLID!r} is locked", 409)
        try:
            os.rename(playlist_path(PLID), playlist_path(name))
        except OSError as e:
            return error(f"failed to rename playlist {PLID!r} to {name!r}: {e}", 500)
        gPlaylists[name] = gPlaylists.pop(PLID)
        gMemberships = compute_memberships(gPlaylists, gTracks)
        return flask.jsonify({"renamed": PLID, "name": name})


@app.route("/playlist/delete/<PLID>", methods=["DELETE"])
def delete_playlist(PLID: str):
    global gMemberships
    with gMutex:
        if PLID not in gPlaylists:
            return error(f"unknown playlist {PLID!r}", 404)
        if PLID in gLocks:
            return error(f"playlist {PLID!r} is locked", 409)
        os.remove(playlist_path(PLID))
        del gPlaylists[PLID]
        gMemberships = compute_memberships(gPlaylists, gTracks)
        return flask.jsonify({"deleted": PLID})


@app.route("/playlist/create/<PLID>", methods=["POST"])
def create_playlist(PLID: str):
    global gPlaylists, gLocks, gMembershipsEpoch
    if _is_bad_playlist_name(PLID):
        return error("invalid playlist name")
    with gMutex:
        if PLID in gPlaylists or PLID in gLocks:
            return error(f"playlist {PLID!r} already exists", 409)
        try:
            gPlaylists[PLID] = []
            write_playlist_file(PLID)
        except OSError as e:
            del gPlaylists[PLID]
            return error(f"failed to create playlist {PLID!r}: {e}", 500)
        # debatable - since the playlist is empty, it may not affect memberships, but we increment the epoch anyway
        gMembershipsEpoch += 1
        return flask.jsonify({"created": PLID})


def _ExtractPlaylistInfo(tracks: list[str]) -> tuple[int, datetime.timedelta, int]:
    missing_tracks = 0
    total_duration = datetime.timedelta()
    total_size = 0
    for filename in tracks:
        rec = gTracks.get(filename)
        if rec is None:
            missing_tracks += 1
            continue
        total_duration += metadata.StrToTimedelta(rec[metadata.DURATION])
        total_size += rec[metadata.FILE_SIZE]
    return missing_tracks, int(total_duration.total_seconds()), total_size


@app.route("/playlists/list")
def list_playlists():
    with gMutex:
        playlists = []
        # we pretend the pseudo playlist is always writable/locked
        playlists.append((metadata.PSEUDO_PLAYLIST, True, len(
            gTracks), * _ExtractPlaylistInfo(list(gTracks.keys()))))
        for name, tracks in sorted(gPlaylists.items()):
            playlists.append(
                [name, name in gLocks, len(tracks), * _ExtractPlaylistInfo(tracks)])
        return flask.jsonify(playlists)


@app.route("/tracks/read", methods=["POST"])
def read_tracks():
    global gTracks, gTracksEpoch
    tracks = flask.request.get_json(silent=True)
    if not isinstance(tracks, list):
        return error("request body must be a JSON array of files")
    with gMutex:
        if not tracks:
            tracks = gTracks.keys()
        metadata_list = [gTracksEpoch]
        for t in tracks:
            if t in gTracks:
                metadata_list.append(gTracks.get(t, None))
            else:
                logging.warning("Track %s not found in track database", t)
        return flask.jsonify(metadata_list)


@app.route("/tracks/delete", methods=["DELETE"])
def delete_tracks():
    global gTracks, gTracksEpoch, gMemberships
    tracks = flask.request.get_json(silent=True)
    if not isinstance(tracks, list) or not all(isinstance(t, str) for t in tracks):
        return error("request body must be a JSON array of files")

    with gMutex:
        for track in tracks:
            if track not in gTracks:
                return error(f"unknown track {track!r}", 404)
            playlists = gMemberships.get(track)
            if playlists:
                return error(f"track {track!r} belongs to a playlist", 404)

        deleted = []
        for track in tracks:
            try:
                trashed = Gio.File.new_for_path(track).trash(None)
            except GLib.Error as e:
                logging.exception("Failed to trash track %s", track)
                return flask.jsonify({"error": f"failed to trash track {track!r}: {e}",
                                      "deleted": deleted}), 500
            if not trashed:
                logging.error("Failed to trash track %s", track)
                return flask.jsonify({"error": f"failed to trash track {track!r}",
                                      "deleted": deleted}), 500
            del gTracks[track]
            deleted.append(track)
        gTracksEpoch += 1
        return flask.jsonify("OK")


@app.route("/tracks/readuncached", methods=["POST"])
def read_tracks_uncached():
    global gTracks, gTracksEpoch
    tracks = flask.request.get_json(silent=True)
    if not isinstance(tracks, list):
        return error("request body must be a JSON array of files")
    with gMutex:
        if not tracks:
            tracks = list(gTracks.keys())
        changed = metadata_cache.BuildMetaDataCache(tracks)
        gTracks.update(changed)
        gTracksEpoch += 1

        metadata_list = [gTracksEpoch]
        for t in tracks:
            if t in gTracks:
                metadata_list.append(gTracks.get(t, None))
            else:
                logging.warning("Track %s not found in track database", t)
        return flask.jsonify(metadata_list)


@app.route("/memberships/read", methods=["POST"])
def read_memberships():
    global gTracks, gMemberships, gMembershipsEpoch
    tracks = flask.request.get_json(silent=True)
    if not isinstance(tracks, list):
        return error("request body must be a JSON array of files")
    with gMutex:
        if not tracks:
            tracks = gTracks.keys()
        memberships = [gMembershipsEpoch]
        for t in tracks:
            m = gMemberships.get(t)
            if m:
                memberships.append([t] + m)
        logging.info("Found %d memberships out of %d",
                     len(memberships) - 1, len(tracks))
        return flask.jsonify(memberships)


@app.route("/clipboard/get/<tag>")
def get_clipboard(tag: str):
    with gMutex:
        if tag not in gClipboard:
            return error(f"unknown clipboard tag {tag!r}", 404)
        return flask.Response(gClipboard[tag], mimetype="application/json")


@app.route("/clipboard/set/<tag>", methods=["POST"])
def set_clipboard(tag: str):
    try:
        value = flask.request.get_data(as_text=True)
    except ValueError:
        return error("request body must be valid JSON")
    with gMutex:
        gClipboard[tag] = value
        return flask.jsonify({"set": tag})


@app.route("/layouts/read")
def read_layouts():
    global gLayouts
    return flask.jsonify(gLayouts)


@app.route("/layout/update/<name>", methods=["POST"])
def update_layout(name: str):
    global gLayouts
    data = flask.request.get_json(silent=True)
    if not isinstance(data, list):
        return error("request body must be a JSON array")
    gLayouts[name] = data
    return flask.jsonify({"updated": name})


@app.route("/queries/read")
def read_queries():
    with gMutex:
        return flask.jsonify(gQueries)


def normalize_query(query: str) -> str:
    return " ".join(query.split())


@app.route("/query/add/<query>", methods=["POST"])
def add_query(query: str):
    query = normalize_query(query)
    with gMutex:
        gQueries[:] = [q for q in gQueries if q != query]
        gQueries.append(query)
        return flask.jsonify({"added": query})


@app.route("/query/delete/<query>", methods=["DELETE"])
def delete_query(query: str):
    query = normalize_query(query)
    with gMutex:
        gQueries[:] = [q for q in gQueries if q != query]
        return flask.jsonify({"deleted": query})


@app.route("/refresh/tracks", methods=["POST"])
def refresh_tracks():
    global gTracks, gTracksDir
    with gMutex:
        all_files = metadata_cache.FindAllTracks([gTracksDir])
        gTracks = metadata_cache.UpdateMetaDataCache(
            all_files, gTracks, num_threads=16)
        return flask.jsonify({"status": "success"})


def main() -> None:
    global gPlaylistDir, gPlaylists, gTracks, gTracksDir, gMemberships, gLayouts, gQueries

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "playlist_dir", help="directory with m3u playlists (no nested directories)")
    parser.add_argument(
        "track_dir", help="directory with audio files (may contain nested directories)")
    parser.add_argument(
        "track_cache", help="directory with audio files (may contain nested directories)", default="")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--skip_cache_update", action='store_true')
    parser.add_argument("--saved-layouts", default="saved_layouts.json")
    parser.add_argument("--saved-queries", default="saved_queries.txt")

    args = parser.parse_args()

    gPlaylistDir = args.playlist_dir
    gTracksDir = args.track_dir

    logging.basicConfig(level=logging.DEBUG,
                        format="%(asctime)s %(levelname)s %(message)s")
    logging.info("Initializing Server")
    all_files = metadata_cache.FindAllTracks([args.track_dir])
    logging.info("Found %d tracks in %s", len(all_files), args.track_dir)
    if args.track_cache:
        logging.info("Using track cache: %s", args.track_cache)
        try:
            gTracks = metadata.ReadJsonDB(args.track_cache)
            logging.info("Read DB cache with %d entries", len(gTracks))
        except FileNotFoundError:
            logging.info("DB file not found, starting with empty DB")
            gTracks = {}
    if not args.skip_cache_update:
        if gTracks:
            logging.info("Updating track cache")
            gTracks = metadata_cache.UpdateMetaDataCache(
                all_files, gTracks, num_threads=16)
        else:
            logging.info("Building track cache")
            gTracks = metadata_cache.BuildMetaDataCache(
                all_files, num_threads=16)

    logging.info("Done scanning all tracks")
    gPlaylists = load_playlists(gPlaylistDir)
    logging.info("%d playlists in %s", len(gPlaylists), gPlaylistDir)

    gMemberships = compute_memberships(gPlaylists, gTracks)
    logging.info("Done scanning %d tracks", len(gTracks))

    if os.path.exists(args.saved_layouts):
        with open(args.saved_layouts, "r", encoding="utf-8") as f:
            gLayouts = json.load(f)
        logging.info("Loaded %d layouts from %s", len(
            gLayouts), args.saved_layouts)

    if layout.DEFAULT_LAYOUT.name not in gLayouts:
        gLayouts[layout.DEFAULT_LAYOUT.name] = layout.DEFAULT_LAYOUT.titles_and_widths

    try:
        with open(args.saved_queries, "r", encoding="utf-8", newline="") as f:
            gQueries = [line.rstrip("\r\n") for line in f]
        logging.info("Loaded %d queries from %s",
                     len(gQueries), args.saved_queries)
    except FileNotFoundError:
        logging.info("Query file %s not found, starting empty",
                     args.saved_queries)
        gQueries = []

    try:
        app.run(host=args.host, port=args.port)
    finally:
        logging.info("Saving queries")
        with gMutex:
            with open(args.saved_queries, "w", encoding="utf-8") as f:
                for query in gQueries:
                    f.write(query + "\n")

        logging.info("Saving layouts")
        with open(args.saved_layouts, "w", encoding="utf-8") as f:
            f.write(json.dumps(gLayouts))

        logging.info("Saving track cache")
        metadata.WriteJsonDB(args.track_cache, gTracks)
        logging.info("Saving complete")


if __name__ == "__main__":
    main()
