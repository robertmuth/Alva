"""Metadata handling for tracks and playlists.

Handles metadata for tracks and playlists, including field definitions,
rendering for display and sorting, and utility functions for track records.

Only a limited number of tags are stored - see 'FIELDS`.
They are stored in an array for performance reasons.
Duplicate tags have their values concatenated using the RS character as a separator.
"""

import datetime
import gzip
import json
import re

from typing import Any

RS = "\x1e"



# name, type, can_be_repeated
FIELDS = [
    ("filename", str, False, str),
    # datetime as ISO string
    ("file_creation_date", str, False, datetime.datetime),
    ("file_modification_date", str, False, datetime.datetime),
    ("file_size", int, False, int),
    ("sample_rate", int, False, int),
    ("sample_bits", int, False, int),
    ("channels", int, False, int),
    ("codec", str, False, str),
    ("track", int, False, int),
    #
    ("duration", str, False, datetime.timedelta),  # timedelta as string
    ("bpm", float, False, float),
    ("publish_date", str, False, datetime.datetime),  # datetime as ISO string
    #
    ("track_peak", float, False, float),
    ("album_peak", float, False, float),
    ("track_gain", float, False, float),
    ("album_gain", float, False, float),

    ("artist", str, True, str),
    ("composer",  str, True, str),
    ("comment",  str, True, str),
    ("title",  str, True, str),
    ("album",  str, True, str),
    ("genre",  str, True, str),
    ("language",  str, True, str),
    #
    ("memberships", str, True, str)
    #
]


TAG_NAME_TO_TAG_NO = {field[0]: index for index, field in enumerate(FIELDS)}

# Field position constants
FILENAME = 0
FILE_CREATION_DATE = 1
FILE_MODIFICATION_DATE = 2
FILE_SIZE = 3
SAMPLE_RATE = 4
SAMPLE_BITS = 5
CHANNELS = 6
CODEC = 7
TRACK = 8
DURATION = 9
BPM = 10
PUBLISH_DATE = 11
TRACK_PEAK = 12
ALBUM_PEAK = 13
TRACK_GAIN = 14
ALBUM_GAIN = 15
ARTIST = 16
COMPOSER = 17
COMMENT = 18
TITLE = 19
ALBUM = 20
GENRE = 21
LANGUAGE = 22
LAST = 23
#
MEMBERSHIPS = 23
#

#

#
# Sanity check
#
for n, f in enumerate(FIELDS):
    name = f[0].upper()
    assert globals()[name] == n, f"{name} does not have the right index {n}"

TrackRecord = list[str | int | float | None]
TrackDB = dict[str, TrackRecord]

INVALID_TRACK = [
    "NO_FILENAME",
    "1911/11/11T11:11:11",
    "1911/11/11T11:11:11",
    #
    0,
    None,
    None,
    None,
    None,
    None,
    #
    "0s",
    None,
    None,
    #
    None,
    None,
    None,
    None,
    #
    "NO_ARTIST",
    None,
    None,
    "MISSING TRACK",
    "NO_ALBUM",
    None,
    None,
]


PSEUDO_PLAYLIST = "@ALL_TRACKS"

def EmptyRecord() -> TrackRecord:
    return [None for _ in range(LAST)]


def AddTag(mi: TrackRecord, tag_no: int, val):
    _, t, r, _ = FIELDS[tag_no]
    assert isinstance(
        val, t), f"expected type {t} for tag {tag_no} but got {repr(val)} rec={mi}"
    field = mi[tag_no]
    if field is None:
        mi[tag_no] = val
    else:
        assert r, f"Repeated tag {tag_no} {repr(val)} rec={mi}"
        assert isinstance(field, str) and isinstance(
            val, str), f"expected str for repeated field {tag_no} but got {repr(val)} rec={mi}"
        if val != field:
            # does not cover all possible dups but most.
            mi[tag_no] = field + RS + val


def RenderSizeForDisplay(size: int) -> str:
    return f"{size/1000000:.1f}"


def RenderDurationForDisplay(dt: datetime.timedelta) -> str:
    s = dt.seconds
    h = dt.seconds // 3600
    s -= h * 3600
    m = s // 60
    s -= m * 60
    h += dt.days * 24

    if False:
        ds = dt.microseconds // 100000
        if h > 0:
            return f"{h}:{m:02}:{s:02}.{ds}"
        else:
            return f"{m}:{s:02}.{ds}"
    else:
        if h > 0:
            return f"{h}:{m:02}:{s:02}"
        else:
            return f"{m}:{s:02}"


def RenderFieldForDisplay(record: TrackRecord, tag_no: int) -> str:
    """Get a specific column value from a SongRecord"""
    if tag_no >= len(record):
        raise ValueError(f"@BAD COL {tag_no}")
    s = record[tag_no]
    if s is None:
        return ""
    if tag_no == DURATION:
        return RenderDurationForDisplay(StrToTimedelta(s))
    return s.replace(RS, " · ")


def RenderRecordForDisplay(record: TrackRecord, tag_nos: list[int]) -> list[str]:
    out = []
    for tag_no in tag_nos:
        lst = record[tag_no]
        if lst is None:
            out.append("")
        else:
            out.append(lst.replace(RS, " · "))
    return out


_UNDEF_FOR_SORT = {
    str: "",
    int: 0,
    float: 0.0,
    datetime.datetime: datetime.datetime.fromtimestamp(0),
    datetime.timedelta: datetime.timedelta()
}


def RenderFieldForSort(record: TrackRecord, tag_no: int) -> Any:
    """Get a specific column value from a SongRecord"""
    if tag_no >= len(record):
        raise ValueError(f"@BAD COL {tag_no}")
    s = record[tag_no]
    _, _, _, t = FIELDS[tag_no]
    if s is None:
        return _UNDEF_FOR_SORT[t]
    elif t == datetime.datetime:
        return StrToDatetime(s)
    elif t == datetime.timedelta:
        return StrToTimedelta(s)
    else:
        # TODO: handles numbers and durations,(Note: date are fine)
        return s
    assert s is not None
    return s


def DatetimeToStr(dt: datetime.datetime) -> str:
    return dt.isoformat()


def TimedeltaToStr(td: datetime.timedelta) -> str:
    out = []
    if td.days > 0:
        out.append(str(td.days))
        out.append("d")
    if td.seconds > 0:
        out.append(str(td.seconds))
        out.append("s")
    if td.microseconds > 0:
        out.append(str(td.microseconds))
        out.append("u")
    return "".join(out)


# not used - we currently keep stuff as strings
class ExtraJsonEncoder(json.JSONEncoder):
    # Override the default method
    def default(self, o):
        if isinstance(o, datetime.datetime):
            return DatetimeToStr(o)
        elif isinstance(o, datetime.timedelta):
            return TimedeltaToStr(o)
        return None


_DURATION_FMT = r"""
^
((?P<dval>\d+)d)?
((?P<hval>\d+)h)?
((?P<mval>\d+)m)?
((?P<sval>\d+)s)?
((?P<uval>\d+)u)?
$"""


def StrToDatetime(x: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(x)


def StrToTimedelta(x: str) -> datetime.timedelta:
    match = re.match(_DURATION_FMT, x, re.VERBOSE)
    if not match:
        raise ValueError(f"cannot parse timedelta {s}")
    d = match.group("dval")
    d = 0 if d is None else int(d)
    #
    h = match.group("hval")
    h = 0 if h is None else int(h)
    #
    m = match.group("mval")
    m = 0 if m is None else int(m)
    #
    s = match.group("sval")
    s = 0 if s is None else int(s)
    #
    u = match.group("uval")
    u = 0 if u is None else int(u)
    return datetime.timedelta(days=d, hours=h, minutes=m, seconds=s, microseconds=u)


def _JsonCleanupDatetime(lst: list[str]):
    for i, x in enumerate(lst):
        lst[i] = StrToDatetime(x)


def _JsonCleanupTimedelta(lst: list[str]):
    for i, x in enumerate(lst):
        lst[i] = StrToTimedelta(x)


def _JsonCleanup(s: TrackRecord):
    _JsonCleanupDatetime(s[PUBLISH_DATE])
    _JsonCleanupDatetime(s[FILE_MODIFICATION_DATE])
    _JsonCleanupTimedelta(s[DURATION])


def _OpenWithGzipSupport(filename, mode: str):
    """Open file, transparently handling gzip (.gz suffix)."""
    if str(filename).endswith(".gz"):
        return gzip.open(filename, mode + "t", encoding="utf-8")
    return open(filename, mode, encoding="utf-8")


def ReadJsonDB(filename) -> TrackDB:
    with _OpenWithGzipSupport(filename, "r") as f:
        track_list = json.load(f)
        # for s in track_list:
        #    _JsonCleanup(s)
        return {s[FILENAME]: s for s in track_list}


def WriteJsonDB(filename: str, db: TrackDB):
    track_list = []
    for k in sorted(db.keys()):
        track_list.append(db[k])
    with _OpenWithGzipSupport(filename, "w") as f:
        # json.dump(track_list, f, cls=ExtraJsonEncoder)
        json.dump(track_list, f)
