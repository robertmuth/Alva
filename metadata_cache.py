#!/usr/bin/python3

import logging
import os
import re
import sys
import base64
import binascii
import io
import struct
import mutagen
import mutagen.mp4
import mutagen.easyid3
import mutagen.flac
import mutagen.id3
import mutagen.apev2
import mutagen.asf
import PIL.Image
import collections
import datetime
import metadata

from concurrent.futures import ProcessPoolExecutor as PoolExecutor
# from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor


_FILENAME_OK = re.compile(r'^[^<>:"\\|*?%]+$')


_TRACK_PATTERNS = [
    re.compile(r'^([0-9]+)[^0-9].*$'),      # leading digits
    re.compile(r'^track([0-9]+)[^0-9].*$'),  # trailing digits
]

MEDIA_EXT = set([
    ".flac",
    ".mp3",
    ".mpc",
    ".m4a",
    ".opus",
    ".ogg",
    #
    ".mp4",
    ".avi",
    ".mkv",
    ".mpg",
    ".webm",
    ".asf",
    ".wmv",
])


_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y %m %d",
    "%Y %m",
    "%Y-%m",
    "%Y%m%d",
    "%Y",
    "%Y-00-00",
]

# IMPORTANT: makes the comment tag available
mutagen.easyid3.EasyID3.RegisterTextKey("comment", "COMM")


IMPORTANT_TAGS = set([
    "title",
    "artist",
    "albumartist",
    "album",
    "genre",
    "bpm",
    "comment",
    "replaygain_track_gain",
    "replaygain_track_peak",
    "replaygain_album_gain",
    "replaygain_album_peak",
])

EASY_TAGS = sorted([k for k in mutagen.easyid3.EasyID3.valid_keys.keys() if "*" not in k] +
                   ["replay_track_gain", "replay_album_gain", "replay_track_peak", "replay_album_peak"])


def _FloatStringToTimeDelta(secs: float) -> datetime.timedelta:
    s = int(secs)
    u = int((secs - s) * 1e6)
    d = datetime.timedelta(seconds=s, microseconds=u)
    return d


def _ParseVal(tag_no, v):
    assert isinstance(v, str), f"{tag_no} {repr(v)}"
    _, unit, _, _ = metadata.FIELDS[tag_no]
    if unit == datetime.datetime:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.datetime.strptime(v, fmt)
            except ValueError:
                continue
        raise ValueError(f"Bad date format: {v}")
    elif unit == datetime.timedelta:
        return _FloatStringToTimeDelta(v)
    elif tag_no == metadata.TRACK:
        return int(v.split("/")[0])
    elif tag_no in (metadata.TRACK_GAIN, metadata.ALBUM_GAIN):
        return float(v.split("dB")[0].strip())
    else:
        return unit(v)


def _SanitizeVal(tag, v):
    if isinstance(v, str):
        return _ParseVal(tag, v)
    elif isinstance(v, list):
        if len(v) > 1:
            return [_SanitizeVal(tag, x) for x in v]
        else:
            return _SanitizeVal(tag, v[0])
    elif isinstance(v, mutagen.id3.TextFrame):
        return _ParseVal(tag, str(v))
    elif isinstance(v, mutagen.mp4.MP4FreeForm):
        return _ParseVal(tag, v.decode("utf-8"))
    elif isinstance(v, mutagen.apev2.APETextValue):
        return _ParseVal(tag, str(v))
    elif isinstance(v, mutagen.asf.ASFUnicodeAttribute):
        return _ParseVal(tag, str(v))
    assert False, f"{repr(v)}"


_TAG_MAPPER = {
    #
    'Title': metadata.TITLE,
    'TIT2': metadata.TITLE,
    'title': metadata.TITLE,
    '©nam': metadata.TITLE,
    'wm/albumtitle': metadata.TITLE,
    #
    'Artist': metadata.ARTIST,
    'TPE1': metadata.ARTIST,
    'artist': metadata.ARTIST,
    '©ART': metadata.ARTIST,
    '©art': metadata.ARTIST,
    'wm/albumartist': metadata.ARTIST,
    'albumartist': metadata.ARTIST,
    #    if isinstance(info, mutagen.flac.StreamInfo):

    'Album': metadata.ALBUM,
    'TALB': metadata.ALBUM,
    'album': metadata.ALBUM,
    'albumtitle': metadata.ALBUM,
    '©alb': metadata.ALBUM,
    #
    'TCON': metadata.GENRE,
    'genre': metadata.GENRE,
    '©gen': metadata.GENRE,
    'wm/genre': metadata.GENRE,
    #
    'tracknumber': metadata.TRACK,
    'track': metadata.TRACK,
    'Track': metadata.TRACK,
    'TRCK': metadata.TRACK,
    'wm/tracknumber': metadata.TRACK,
    #

    'bpm': metadata.BPM,
    'tbpm': metadata.BPM,
    'TBPM': metadata.BPM,
    'jr/bpm': metadata.BPM,
    'wm/beatsperminute': metadata.BPM,
    #
    # 'RVA2:album': metadata.ALBUM_GAIN,
    'Replaygain_Album_Gain': metadata.ALBUM_GAIN,
    'replaygain_album_gain': metadata.ALBUM_GAIN,
    'REPLAYGAIN_ALBUM_GAIN': metadata.ALBUM_GAIN,
    'TXXX:REPLAYGAIN_ALBUM_GAIN': metadata.ALBUM_GAIN,
    'TXXX:replaygain_album_gain': metadata.ALBUM_GAIN,
    '----:com.apple.iTunes:replaygain_album_gain': metadata.ALBUM_GAIN,
    #
    'replaygain_album_peak': metadata.ALBUM_PEAK,
    'Replaygain_Album_Peak':  metadata.ALBUM_PEAK,
    'TXXX:REPLAYGAIN_ALBUM_PEAK': metadata.ALBUM_PEAK,
    'TXXX:replaygain_album_peak': metadata.ALBUM_PEAK,
    '----:com.apple.iTunes:replaygain_album_peak': metadata.ALBUM_PEAK,
    #
    'replaygain_track_peak': metadata.TRACK_PEAK,
    'Replaygain_Track_Peak': metadata.TRACK_PEAK,
    'TXXX:REPLAYGAIN_TRACK_PEAK': metadata.TRACK_PEAK,
    'TXXX:replaygain_track_peak': metadata.TRACK_PEAK,
    '----:com.apple.iTunes:replaygain_track_peak': metadata.TRACK_PEAK,
    #
    # 'RVA2:track': metadata.TRACK_GAIN,
    'Replaygain_Track_Gain': metadata.TRACK_GAIN,
    'replaygain_track_gain': metadata.TRACK_GAIN,
    'REPLAYGAIN_TRACK_GAIN': metadata.TRACK_GAIN,
    'TXXX:REPLAYGAIN_TRACK_GAIN': metadata.TRACK_GAIN,
    'TXXX:replaygain_track_gain': metadata.TRACK_GAIN,
    '----:com.apple.iTunes:replaygain_track_gain': metadata.TRACK_GAIN,
    #
    'composer': metadata.COMPOSER,
    'TCOM': metadata.COMPOSER,
    'Composer': metadata.COMPOSER,
    #
    'comment': metadata.COMMENT,
    'Comment': metadata.COMMENT,
    'COMM': metadata.COMMENT,
    #
    'TXXX:QuodLibet::language': metadata.LANGUAGE,
    'language': metadata.LANGUAGE,
    '----:com.apple.iTunes:LANGUAGE': metadata.LANGUAGE,
    #
    'date': metadata.PUBLISH_DATE,
    'TDRC': metadata.PUBLISH_DATE,
    #
    'copyright': None,
}

H = collections.defaultdict(int)


def PopulateMetaInfo(mi: metadata.TrackRecord, f,  key_vals):
    for key, val in key_vals:
        tag = _TAG_MAPPER.get(key)
        if tag is None:
            H[key] += 1
            continue
        # if tag == metadata.TRACK_GAIN:
        #    print(f, key, val)

        v = _SanitizeVal(tag, val)
        # print (f, key, val, v)

        if isinstance(v, list):
            # if len(val) > 1:
            #    print(f, key, val)
            for x in v:
                metadata.AddTag(mi, tag, x)
        else:
            metadata.AddTag(mi, tag, v)


def _MtimeNsToDatetime(ns: int) -> datetime.datetime:
    """Convert st_mtime_ns to a naive UTC datetime.

    Uses integer arithmetic (float division of ~1.7e18 ns loses the
    sub-microsecond digits) and UTC so that values are comparable
    across machines and timezones (fromtimestamp() returns local
    wall-clock time, which differs between timezones).
    """
    sec, rem = divmod(ns, 10**9)
    dt = datetime.datetime.fromtimestamp(sec, datetime.timezone.utc)
    return dt.replace(tzinfo=None) + datetime.timedelta(microseconds=rem // 1000)


def _ExtractMetadataInfo(out,  info, filename):
    if isinstance(info, mutagen.flac.StreamInfo):
        metadata.AddTag(out, metadata.CODEC, "flac")
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.SAMPLE_BITS,
                        info.bits_per_sample)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
    elif isinstance(info, mutagen.mp3.MPEGInfo):
        metadata.AddTag(out, metadata.CODEC, "mp3")
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
        # metadata.AddTag(out, metadata.SAMPLE_BITS, 16)
    elif isinstance(info, mutagen.mp4.MP4Info):
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.SAMPLE_BITS,
                        info.bits_per_sample)
        metadata.AddTag(out, metadata.CODEC, info.codec)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
    elif isinstance(info, mutagen.musepack.MusepackInfo):
        metadata.AddTag(out, metadata.CODEC, "musepack")
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
    elif isinstance(info, mutagen.oggopus.OggOpusInfo):
        metadata.AddTag(out, metadata.CODEC, "oggopus")
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        # metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
    elif isinstance(info, mutagen.asf.ASFInfo):
        metadata.AddTag(out, metadata.CODEC, "asf")
        metadata.AddTag(out, metadata.DURATION, metadata.TimedeltaToStr(
            _FloatStringToTimeDelta(info.length)))
        metadata.AddTag(out, metadata.SAMPLE_RATE, info.sample_rate)
        metadata.AddTag(out, metadata.CHANNELS, info.channels)
    else:
        logging.error(f"UNKNOWN {type(info)} in {filename}")
        assert False


def ExtractMetadata(f, easy=False) -> metadata.TrackRecord | None:
    """Extract metadata for the given file.
    Note: "easy" is an order of magnitude slower than the default method.
    """
    out = metadata.EmptyRecord()
    metadata.AddTag(out, metadata.FILENAME, f)
    stat = os.stat(f)
    metadata.AddTag(out, metadata.FILE_SIZE, stat.st_size)
    metadata.AddTag(out, metadata.FILE_CREATION_DATE,
                    metadata.DatetimeToStr(_MtimeNsToDatetime(stat.st_ctime_ns)))
    metadata.AddTag(out, metadata.FILE_MODIFICATION_DATE,
                    metadata.DatetimeToStr(_MtimeNsToDatetime(stat.st_mtime_ns)))
    try:
        metainfo = mutagen.File(f)
    except Exception as err:
        logging.error("Error processing file %s: %s", f, err)
        metadata.AddTag(out, metadata.DURATION, "0s")

        return out
    if not metainfo:
        metadata.AddTag(out, metadata.DURATION, "0s")

        logging.error("Failed to read metadata for file %s", f)
        return out

    if easy:

        for canonical, tag in [
            ("bpm", metadata.BPM),
            ("date", metadata.PUBLISH_DATE),
            ("replaygain_track_gain", metadata.TRACK_GAIN),
            ("replaygain_album_gain", metadata.ALBUM_GAIN),
            ("replaygain_track_peak", metadata.TRACK_PEAK),
            ("replaygain_album_peak", metadata.ALBUM_PEAK),
            ("artist", metadata.ARTIST),
            ("composer", metadata.COMPOSER),
            ("comment", metadata.COMMENT),
            ("title", metadata.TITLE),
            ("album", metadata.ALBUM),
            ("genre", metadata.GENRE),
            ("language", metadata.LANGUAGE),
            ("channels", metadata.CHANNELS)
        ]:
            for val in metainfo.get(canonical, []):
                metadata.AddTag(out, tag, _ParseVal(tag, val))
    else:
        if metainfo.info:
            _ExtractMetadataInfo(out, metainfo.info, f)
        else:
            logging.error("No metadata infofound for file %s", f)
        PopulateMetaInfo(out, f, metainfo.items())
    assert out[metadata.DURATION] is not None, f"Missing duration for file {f}"

    return out


def _AsfPictureData(value: bytes) -> bytes:
    if len(value) < 5:
        raise ValueError("short ASF picture header")
    size = struct.unpack_from("<I", value, 1)[0]
    offset = 5
    for _ in range(2):
        while offset + 1 < len(value) and value[offset:offset + 2] != b"\0\0":
            offset += 2
        if offset + 1 >= len(value):
            raise ValueError("unterminated ASF picture string")
        offset += 2
    if len(value) - offset < size:
        raise ValueError("short ASF picture data")
    return value[offset:offset + size]


def _EmbeddedPictures(audio, track: str):
    for picture in getattr(audio, "pictures", []):
        yield picture.data
    tags = audio.tags
    if tags is None:
        return
    if isinstance(tags, mutagen.id3.ID3):
        for picture in tags.getall("APIC"):
            yield picture.data
    elif isinstance(tags, mutagen.mp4.MP4Tags):
        yield from tags.get("covr", [])
    elif isinstance(tags, mutagen.apev2.APEv2):
        for key in ("Cover Art (Front)", "Cover Art (Back)"):
            value = tags.get(key)
            if isinstance(value, mutagen.apev2.APEBinaryValue):
                _, separator, data = bytes(value).partition(b"\0")
                if separator:
                    yield data
                else:
                    logging.warning("Invalid APE picture in %s", track)
    elif isinstance(tags, mutagen.asf.ASFTags):
        for value in tags.get("WM/Picture", []):
            try:
                yield _AsfPictureData(value.value)
            except (ValueError, struct.error) as err:
                logging.warning("Invalid ASF picture in %s: %s", track, err)
    else:
        for value in tags.get("metadata_block_picture", []):
            try:
                yield mutagen.flac.Picture(base64.b64decode(value, validate=True)).data
            except (binascii.Error, ValueError, struct.error, mutagen.MutagenError) as err:
                logging.warning(
                    "Invalid embedded picture in %s: %s", track, err)
        for value in tags.get("coverart", []):
            try:
                yield base64.b64decode(value, validate=True)
            except (binascii.Error, ValueError) as err:
                logging.warning(
                    "Invalid embedded picture in %s: %s", track, err)


def LoadCoverArtEmbedded(track: str) -> PIL.Image.Image | None:
    """Load embedded artwork, or a PNG/JPEG in the track's directory."""
    try:
        audio = mutagen.File(track)
    except (mutagen.MutagenError, OSError) as err:
        logging.warning("Cannot read embedded artwork from %s: %s", track, err)
        audio = None
    if audio is not None:
        for data in _EmbeddedPictures(audio, track):
            try:
                with PIL.Image.open(io.BytesIO(data)) as image:
                    return image.copy()
            except (OSError, ValueError) as err:
                logging.warning(
                    "Cannot decode embedded artwork in %s: %s", track, err)
    return None


def LoadCoverArtDirectory(track: str) -> PIL.Image.Image | None:
    directory = os.path.dirname(track) or "."
    try:
        names = sorted(os.listdir(directory))
    except OSError as err:
        logging.warning("Cannot list artwork directory %s: %s", directory, err)
        return None
    for name in names:
        if os.path.splitext(name)[1].lower() not in (".png", ".jpg", ".jpeg"):
            continue
        filename = os.path.join(directory, name)
        try:
            with PIL.Image.open(filename) as image:
                return image.copy()
        except (OSError, ValueError) as err:
            logging.warning("Cannot load artwork %s: %s", filename, err)
    return None


def BuildMetaDataCache(tracks: list[str], num_threads: int = 16) -> dict:
    db = {}
    # Chunking amortizes inter-process communication overhead: each
    # worker gets a batch of files per round trip instead of one file.
    chunksize = max(1, len(tracks) // (num_threads * 16))
    with PoolExecutor(max_workers=num_threads) as executor:
        results = list(executor.map(
            ExtractMetadata, tracks, chunksize=chunksize))
    for v in results:
        db[v[metadata.FILENAME]] = v
    logging.info("Built metadata cache for %d files", len(tracks))
    return db


def FindAllTracks(directories: list[str]) -> list[str]:
    all_files = []
    for d in directories:
        for root, dirs, files in os.walk(d):
            for f in files:
                _, ext = os.path.splitext(f)
                if ext.lower() in MEDIA_EXT:
                    all_files.append(os.path.join(root, f))
    return all_files


def GetFileModificationTime(f: str) -> str:
    return _MtimeNsToDatetime(os.stat(f).st_mtime_ns).isoformat()


def UpdateMetaDataCache(tracks: list[str], old_db: dict,
                        num_threads: int = 16) -> dict:
    """Produce a new DB for the song files under directories.

    Records whose file modification time is unchanged are copied from
    old_db; new or modified files are re-read from disk. Files that no
    longer exist are dropped.
    """
    db = {}
    stale = []
    chunksize = max(1, len(tracks) // (num_threads * 16))
    with PoolExecutor(max_workers=num_threads) as executor:
        mod_times = list(executor.map(
            GetFileModificationTime, tracks, chunksize=chunksize))
    logging.info("Got modification times for %d tracks", len(tracks))
    for f, mtime_new in zip(tracks, mod_times):
        rec = old_db.get(f)
        if rec is None or rec[metadata.FILE_MODIFICATION_DATE] != mtime_new:
            stale.append(f)
            logging.debug("stale file: %s new=%s old=%s", f, mtime_new,
                          None if rec is None else
                          rec[metadata.FILE_MODIFICATION_DATE])
        else:
            db[f] = rec
    logging.info("%d unchanged, %d to re-read", len(db), len(stale))
    if stale:
        db_new = BuildMetaDataCache(stale, num_threads)
        logging.info(
            "Built metadata cache for %d new/modified files", len(db_new))
        db.update(db_new)
    logging.info(
        "Updated metadata cache with %d new/modified files", len(stale))
    return db


# ======================================================================
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    all_files = FindAllTracks(sys.argv[2:])
    logging.info("Found %d track files", len(all_files))

    db_json_file = sys.argv[1] if len(sys.argv) > 1 else "db.json"

    logging.info("Using DB cache: %s", db_json_file)
    try:
        db = metadata.ReadJsonDB(db_json_file)
        logging.info("Read DB cache with %d entries", len(db))
    except FileNotFoundError:
        logging.info("DB file not found, starting with empty DB")
        db = {}

    if db:
        logging.info("Updating metadata cache - size=%d", len(db))
        db = UpdateMetaDataCache(all_files, db, num_threads=16)
    else:
        logging.info("Building metadata cache from scratch")
        db = BuildMetaDataCache(all_files, num_threads=16)

    logging.info("Writing metadata cache with %d entries", len(db))
    metadata.WriteJsonDB(db_json_file, db)
    logging.info("Writing metadata cache completed")

    # threshold = max(len(all_files) / 1000, 2.0)
    # print(f"files={len(all_files)} threshold={threshold}")
    # for k, v in H.items():
    #     if v < threshold:
    #        continue
    #    print(k, v)
    sys.exit(0)


# ======================================================================
# eof
# ======================================================================
