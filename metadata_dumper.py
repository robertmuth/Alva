#!/usr/bin/python3
import sys
import logging
import os
from typing import Any
#
import mutagen
import mutagen.mp4
import mutagen.flac
import mutagen.mp3
import mutagen.asf
import mutagen.musepack
import mutagen.oggopus
import mutagen.easyid3


SUPPORTED_STREAM_KINDS = set([
    mutagen.flac.StreamInfo,
    mutagen.mp3.MPEGInfo,
    mutagen.mp4.MP4Info,
    mutagen.musepack.MusepackInfo,
    mutagen.oggopus.OggOpusInfo,
    #
    mutagen.asf.ASFInfo,
])


def shorten(s) -> str:
    if isinstance(s, str):
        if "\n" in s:
            return s.split("\n")[0] + " ... "
    return s


def DumpMetadataStd(filename: str):
    audio = mutagen.File(filename, easy=True)
    if not audio:
        print(f"Unsupported or unrecognized audio file: {filename}")
        return
    for k in audio.keys():
        print(f"{k}: {audio[k]}")


def ExtractMetadataRaw(filename: str) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    out.append(("Filename", [filename]))

    try:
        audio = mutagen.File(filename)
        if not audio:
            raise ValueError("Unsupported or unrecognized audio file")
        info = audio.info
        if type(info) not in SUPPORTED_STREAM_KINDS:
            raise ValueError(f"Unsupported stream kind: {type(info)}")
        out.append(("Stream-Kind", [str(type(info))]))
        if hasattr(info, "codec"):
            out.append(("Codec", [info.codec]))
        if hasattr(info, "length"):
            out.append(("Duration", [info.length]))
        if hasattr(info, "bitrate"):
            out.append(("Bitrate", [info.bitrate]))
        if hasattr(info, "sample_rate"):
            out.append(("SampleRate", [info.sample_rate]))
        if hasattr(info, "bits_per_sample"):
            out.append(("BitsperSample", [info.bits_per_sample]))
        if hasattr(info, "channels"):
            out.append(("Channels", [info.channels]))
        for key, value in audio.items():
            out.append((key, value))
    except Exception as ex:
        out.append(("Error", str(ex)))
    return out


# ======================================================================
if __name__ == "__main__":
    import metadata_cache

    def raise_walk_error(error: OSError) -> None:
        raise error

    def DumpMetadata(filename: str):
        print("\nMetadata for %s:" % filename)
        pairs = ExtractMetadataRaw(filename)
        for key, value in pairs:
            key = key.replace("----:com.apple.", "")
            if isinstance(type(value), (list, tuple)):
                if len(value) == 1:
                    print(f"  {key:30}: {shorten(value[0])}")
                else:
                    print(f"  {key:30}:")
                    for item in value:
                        print(f"    {shorten(item)}")
            else:
                print(f"  {key:30}: {value}")
        DumpMetadataStd(filename)

    print ("All standard/easy tags:")
    for tag in sorted(mutagen.easyid3.EasyID3.valid_keys.keys()):
         print(f"  {tag}")
    for filename in sys.argv[1:]:
        if os.path.isdir(filename):
            for root, _, files in os.walk(filename, onerror=raise_walk_error):
                for name in files:
                    if os.path.splitext(name)[1].lower() in metadata_cache.MEDIA_EXT:
                        DumpMetadata(os.path.join(root, name))
        elif os.path.splitext(filename)[1].lower() in metadata_cache.MEDIA_EXT:
            DumpMetadata(filename)
