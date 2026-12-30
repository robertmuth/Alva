"""Media player utilities for handling audio playback and RMS value extraction via GStreamer"""
from typing import Callable, Optional, Sequence


import math
import threading
import time


import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstPbutils', '1.0')
gi.require_version('GstController', '1.0')
#
from gi.repository import Gst, GLib, GstPbutils, GstController


# Initialize GStreamer
Gst.init(None)


def GetTrackLengthNano(filename: str) -> int | None:
    uri = Gst.filename_to_uri(filename)
    # Create a Discoverer with a 5-second timeout (in nanoseconds)
    discoverer = GstPbutils.Discoverer.new(5 * Gst.SECOND)

    # Synchronously inspect the file
    info = discoverer.discover_uri(uri)

    # Duration is returned in nanoseconds; divide by Gst.SECOND for seconds
    duration = info.get_duration()
    if duration <= 0 or duration == Gst.CLOCK_TIME_NONE:
        return None
    return duration


_GST_RMS_COMMAND_TEMPLATE = """
uridecodebin name=uridec
    ! audioconvert
    ! level name=audiolevel interval=%d post-messages=true
    ! fakesink sync=false
"""


SPECTRUM_MIN_DB = -80

_GST_SPECTRUM_COMMAND_TEMPLATE = """
uridecodebin name=uridec
    ! audioconvert
    ! spectrum bands=%d threshold=%d interval=%d post-messages=true message-magnitude=true
    ! fakesink sync=false
"""


class RmsElementHandler:
    def __init__(self, values):
        self.rms_values = values

    def handle_message(self, structure):
        if structure.get_name() == "level":
            rms_db = structure.get_value("rms")
            if rms_db and all(not math.isnan(x) for x in rms_db):
                # Calculate average of all channels (usually 2)
                rms_db_avg = sum(rms_db) / len(rms_db)
                # Normalize dB value to value between 0 and 1
                rms = pow(10, (rms_db_avg / 20))
                self.rms_values.append(rms)


class SpectrumElementHandler:
    def __init__(self, values: list[list[float]]):
        self.values = values

    def handle_message(self, structure):
        if structure.get_name() == "spectrum":
            success, magnitudes = structure.get_list("magnitude")
            if not success or not magnitudes.n_values:
                raise ValueError("Spectrum message has no magnitudes")
            values = [magnitudes.get_nth(i)
                      for i in range(magnitudes.n_values)]
            if not all(math.isfinite(value) for value in values):
                raise ValueError(
                    "Spectrum message contains non-finite magnitudes")
            self.values.append(values)


def _StartPipelineGeneric(filename: str,
                          pipeline_cmd: str,
                          element_handler: Callable[[Gst.Structure], None],
                          condition: threading.Condition):
    uri = Gst.filename_to_uri(filename)
    pipeline = Gst.parse_launch(pipeline_cmd)
    pipeline.get_by_name("uridec").set_property("uri", uri)
    bus = pipeline.get_bus()
    bus_id = None
    stop_lock = threading.Lock()
    stopped = False

    def stop_pipeline():
        nonlocal stopped
        with stop_lock:
            if stopped:
                return
            with condition:
                condition.notify()
            stopped = True
            pipeline.set_state(Gst.State.NULL)
            bus.remove_signal_watch()
            bus.disconnect(bus_id)

    def duration_nano() -> Optional[int]:
        success, duration = pipeline.query_duration(Gst.Format.TIME)
        if success:
            return duration
        else:
            return None

    def on_bus_message(bus, message: Gst.Message):
        t = message.type
        if t == Gst.MessageType.ERROR:
            error, debug = message.parse_error()
            print(
                f"Error received from element {message.src.get_name()}: {error}")
            print(f"Debugging information: {debug}")
            stop_pipeline()
        elif t == Gst.MessageType.WARNING:
            err, debug = message.parse_warning()
            print(f"Warning: {err.message} {debug}")
        elif t == Gst.MessageType.INFO:
            err, debug = message.parse_info()
            print(f"Info: {err.message} {debug}")
        # elif t == Gst.MessageType.STREAM_START:
        #    print("Stream started.")
        # elif t == Gst.MessageType.NEW_CLOCK:
        #    print("New clock provided by the pipeline.")
        # elif t == Gst.MessageType.LATENCY:
        #    print(f"Latency message received.")
        # elif t == Gst.MessageType.ASYNC_DONE:
        #    print("Asynchronous operation completed.")
        elif t == Gst.MessageType.DURATION_CHANGED:
            d = duration_nano()
            if d is not None:
                d = d / 1e9
            print(f"Duration of the stream has changed: {d}")

        elif t == Gst.MessageType.EOS:
            stop_pipeline()
            print("End of stream received.")
        elif t == Gst.MessageType.ELEMENT:
            try:
                element_handler(message.get_structure())
            except (TypeError, ValueError) as error:
                print(f"Invalid audio analysis message: {error}")
                stop_pipeline()
        # elif t == Gst.MessageType.STATE_CHANGED:
        #    old_state, new_state, pending_state = message.parse_state_changed()
        #    print(f"State change {old_state.value_nick} -> {new_state.value_nick}, pending: {pending_state.value_nick}")

    bus_id = bus.connect("message", on_bus_message)
    bus.add_signal_watch()
    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        print("Failed to start pipeline")
        stop_pipeline()
    return stop_pipeline


def ExtractRmsValues(filename: str, num_intervals: int) -> list[float]:
    nano_duration = GetTrackLengthNano(filename)
    if nano_duration is None:
        raise ValueError("Could not determine audio duration")
    interval = nano_duration // num_intervals

    condition = threading.Condition()

    values = []
    _StartPipelineGeneric(filename, _GST_RMS_COMMAND_TEMPLATE %
                          interval, RmsElementHandler(values).handle_message, condition)
    with condition:
        condition.wait(timeout=2.0)
    return values


def ExtractSpectrumValues(filename: str, num_intervals: int, bands: int) -> list[list[float]]:
    """Return magnitude values in dB for each time interval and frequency band."""

    nano_duration = GetTrackLengthNano(filename)
    if nano_duration is None:
        raise ValueError("Could not determine audio duration")
    interval = nano_duration // num_intervals

    condition = threading.Condition()
    values = []
    _StartPipelineGeneric(
        filename, _GST_SPECTRUM_COMMAND_TEMPLATE % (
            bands, SPECTRUM_MIN_DB, interval),
        SpectrumElementHandler(values).handle_message, condition)
    with condition:
        condition.wait(timeout=2.0)
    return values


def _MakePipelineForMediaPlaying(event_logger: callable, tag_reporter: callable):
    """

    Pipeline Stages
    * Audio filter
      - unifier (audioconvert)
      - rgvolume (ReplayGain volume)
      - converter (audioconvert)
      - envelope-volume (volume)
    """

    pipeline = Gst.ElementFactory.make("playbin", "video-player")
    # Create the audio filter bin and its elements
    audio_filter = Gst.Bin.new("audio-filter")
    unifier = Gst.ElementFactory.make("audioconvert", "unifier")
    unifier_format = Gst.ElementFactory.make("capsfilter", "unifier-format")
    rgvolume = Gst.ElementFactory.make("rgvolume", "replaygain-volume")
    converter = Gst.ElementFactory.make("audioconvert", "converter")
    volume = Gst.ElementFactory.make("volume", "envelope-volume")
    if not all((pipeline, audio_filter, unifier, unifier_format, rgvolume, converter, volume)):
        raise RuntimeError("Could not create required GStreamer elements")
    unifier_format.set_property(
        "caps", Gst.Caps.from_string("audio/x-raw,format=F32LE"))
    # unifier_format.set_property("caps", Gst.Caps.from_string("audio/x-raw,format=S32LE"))
    rgvolume.set_property("fallback-gain", 0.0)
    rgvolume.set_property("album-mode", False)
    rgvolume.set_property("pre-amp", 0.0)
    for element in (unifier, unifier_format, rgvolume, converter, volume):
        audio_filter.add(element)

    if (not unifier.link(unifier_format)
            or not unifier_format.link(rgvolume)
            or not rgvolume.link(converter)
            or not converter.link(volume)):
        raise RuntimeError("Could not link ReplayGain audio filter")
    for name, element, pad_name in (
        ("sink", unifier, "sink"),
        ("src", volume, "src"),
    ):
        pad = Gst.GhostPad.new(name, element.get_static_pad(pad_name))
        if not pad or not audio_filter.add_pad(pad):
            raise RuntimeError(f"Could not create audio filter {name} pad")
    pipeline.set_property("audio-filter", audio_filter)

    # Listen to the pipeline bus for EOS (End of Stream) or Errors
    bus: Gst.Bus = pipeline.get_bus()
    bus.add_signal_watch()

    def on_bus_message(bus, message):
        t = message.type
        if t == Gst.MessageType.EOS:
            event_logger("Playback finished.")
            pipeline.set_state(Gst.State.NULL)

        elif t == Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            event_logger(f"Error: {err.message}")
            pipeline.set_state(Gst.State.NULL)

        elif t == Gst.MessageType.WARNING:
            err, debug = message.parse_warning()
            event_logger(f"Warning: {err.message}")
        elif t == Gst.MessageType.INFO:
            err, debug = message.parse_info()
            event_logger(f"Info: {err.message}")
        elif t == Gst.MessageType.STREAM_START:
            event_logger("Stream started.")
        elif t == Gst.MessageType.STREAM_STATUS:
            status_type, owner = message.parse_stream_status()
            print(
                f"\nStream status changed: {status_type.value_nick}, owner: {owner.get_name()}")
        elif t == Gst.MessageType.NEW_CLOCK:
            event_logger("New clock provided by the pipeline.")
        elif t == Gst.MessageType.LATENCY:
            event_logger(f"Latency message received.")
        elif t == Gst.MessageType.ASYNC_DONE:
            event_logger("Asynchronous operation completed.")
        elif t == Gst.MessageType.DURATION_CHANGED:
            event_logger("Duration of the stream has changed.")
        elif t == Gst.MessageType.TAG:
            tag_list = message.parse_tag()
            for i in range(tag_list.n_tags()):
                tag_name = tag_list.nth_tag_name(i)
                tag_value = tag_list.get_string(tag_name)[1]
                tag_reporter(tag_name, tag_value)
        elif t == Gst.MessageType.STATE_CHANGED:
            if False:
                old_state, new_state, pending_state = message.parse_state_changed()
                event_logger(
                    f"Statechange {message.src.get_name()} : {old_state.value_nick} -> {new_state.value_nick}.")
        else:
            event_logger(f"Received UNKNOWN message: {t}, {message}\n")
        return True

    bus.connect("message", on_bus_message)
    return pipeline


class GstBackgroundLoop:
    def __init__(self):
        # this is need for the dispatch of bus messages
        self.loop: GLib.MainLoop = GLib.MainLoop()
        self.thread = threading.Thread(target=self._run_pipeline)
        self.thread.start()

    def loop_is_running(self) -> bool:
        return self.loop.is_running()

    def stop_loop(self):
        self.loop.quit()
        self.thread.join()

    def _run_pipeline(self):
        try:
            self.loop.run()
        except KeyboardInterrupt:
            print("\nPlayback interrupted by user.")
        finally:
            print("cleaning up pipeline...")


def _MakeVolumeEnvelopeControl(volume_envelope: Sequence[tuple[int, float]]):
    control = GstController.InterpolationControlSource.new()
    control.set_property("mode", GstController.InterpolationMode.LINEAR)
    for position, gain in volume_envelope:
        if not control.set(position, float(gain)):
            raise RuntimeError("Could not set volume envelope point")
    return control


class MediaPipeline:
    def __init__(self, logger: callable, tag_reporter: callable):
        self._tag_reporter = tag_reporter
        self.tag_cache = {}
        self.pipeline = _MakePipelineForMediaPlaying(
            logger, self._filtering_tag_reporter)
        self.replay_gain = True
        self.playback_rate = 1.0

    def _filtering_tag_reporter(self, tag: str, value: str):
        if tag not in self.tag_cache or self.tag_cache[tag] != value:
            self.tag_cache[tag] = value
            self._tag_reporter(tag, value)

    def play_url(self, url: str, play_range: tuple[int, int] | None = None,
                 volume_envelope: Sequence[tuple[int, float]] | None = None):
        """Play with optional (track nanoseconds, linear volume) envelope points."""
        self.pipeline.set_state(Gst.State.NULL)
        self.tag_cache.clear()
        self.playback_rate = 1.0
        volume = self.pipeline.get_property(
            "audio-filter").get_by_name("envelope-volume")
        binding = volume.get_control_binding("volume")
        if binding and not volume.remove_control_binding(binding):
            raise RuntimeError("Could not remove previous volume envelope")
        if volume_envelope:
            control = _MakeVolumeEnvelopeControl(volume_envelope)
            binding = GstController.DirectControlBinding.new_absolute(
                volume, "volume", control)
            if not binding or not volume.add_control_binding(binding):
                raise RuntimeError("Could not bind volume envelope")
            volume.set_property("volume", volume_envelope[0][1])

        else:
            volume.set_property("volume", 1.0)

        self.pipeline.set_property("uri", url)
        if play_range is not None:
            self.pipeline.set_state(Gst.State.PAUSED)
            self._get_state()  # ensure the pipeline has processed the state change
            self.pipeline.send_event(
                Gst.Event.new_seek(
                    self.playback_rate,
                    Gst.Format.TIME,
                    # FASTER seek with "KEY_UNIT"
                    Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                    Gst.SeekType.SET,
                    play_range[0],
                    Gst.SeekType.SET,
                    play_range[1],
                )
            )
        self.pipeline.set_state(Gst.State.PLAYING)

    def _get_state(self) -> tuple[int, int, int]:
        return self.pipeline.get_state(Gst.CLOCK_TIME_NONE)

    def state_is_playing(self) -> bool:
        return self.pipeline.get_state(Gst.Format.TIME)[1] == Gst.State.PLAYING

    def state_is_paused(self) -> bool:
        return self.pipeline.get_state(Gst.Format.TIME)[1] == Gst.State.PAUSED

    def state_is_stopped(self) -> bool:
        return self.pipeline.get_state(Gst.Format.TIME)[1] == Gst.State.NULL

    def query_position_nano(self) -> Optional[int]:
        success, position = self.pipeline.query_position(Gst.Format.TIME)
        if success:
            return position
        else:
            return None

    def seek_absolute_nano(self, position: int) -> bool:
        """Seek to a position in nanoseconds; return whether the seek was accepted."""
        return self._seek_at_rate(position, self.playback_rate)

    def _seek_at_rate(self, position: int, rate: float) -> bool:
        return self.pipeline.seek(
            rate,
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
            Gst.SeekType.SET,
            position,
            Gst.SeekType.NONE,
            -1,
        )

    def change_playback_rate(self, factor: float) -> bool:
        """Multiply the playback rate, keeping the current position."""
        new_rate = self.playback_rate * factor
        if not 0 < new_rate < float("inf"):
            return False
        position = self.query_position_nano()
        if position is None or not self._seek_at_rate(position, new_rate):
            return False
        self.playback_rate = new_rate
        return True

    def seek_relative_nano(self, offset: int) -> bool:
        """Seek by a signed nanosecond offset from the current position."""
        position = self.query_position_nano()
        if position is None:
            return False
        return self.seek_absolute_nano(max(0, position + offset))

    def query_duration_nano(self) -> Optional[int]:
        success, duration = self.pipeline.query_duration(Gst.Format.TIME)
        if success:
            return duration
        else:
            return None

    def stop_pipeline(self):
        self.pipeline.set_state(Gst.State.NULL)

    def enable_replay_gain(self) -> None:
        """Link rgvolume back into the audio pipeline."""
        if self.replay_gain:
            return
        # Pause the pipeline before unlinking
        self.pipeline.set_state(Gst.State.PAUSED)
        audio_filter = self.pipeline.get_property("audio-filter")
        unifier_format = audio_filter.get_by_name("unifier-format")
        rgvolume = audio_filter.get_by_name("replaygain-volume")
        converter = audio_filter.get_by_name("converter")

        unifier_format.unlink(converter)
        unifier_format.link(rgvolume)
        rgvolume.link(converter)
        # Resume the pipeline after linking
        self.pipeline.set_state(Gst.State.PLAYING)
        self.replay_gain = True

    def disable_replay_gain(self) -> None:
        """Unlink rgvolume from the audio pipeline, bypassing it."""
        if not self.replay_gain:
            return
        # Pause the pipeline before unlinking
        self.pipeline.set_state(Gst.State.PAUSED)
        audio_filter = self.pipeline.get_property("audio-filter")
        unifier_format = audio_filter.get_by_name("unifier-format")
        rgvolume = audio_filter.get_by_name("replaygain-volume")
        converter = audio_filter.get_by_name("converter")

        unifier_format.unlink(rgvolume)
        rgvolume.unlink(converter)
        unifier_format.link(converter)
        # Resume the pipeline after linking
        self.pipeline.set_state(Gst.State.PLAYING)
        self.replay_gain = False

    def toggle_replay_gain(self) -> bool:
        if self.replay_gain:
            self.disable_replay_gain()
            return False
        else:
            self.enable_replay_gain()
            return True

    def play(self):
        if not self.state_is_playing():
            self.pipeline.set_state(Gst.State.PLAYING)

    def pause(self):
        if not self.state_is_paused():
            self.pipeline.set_state(Gst.State.PAUSED)

    def stop(self):
        self.pipeline.set_state(Gst.State.NULL)

    def toggle_pause_play(self) -> bool:
        if self.state_is_playing():
            self.pipeline.set_state(Gst.State.PAUSED)
            return False
        else:
            self.pipeline.set_state(Gst.State.PLAYING)
            return True


if __name__ == "__main__":
    import sys
    import select
    import os

    loop = GstBackgroundLoop()

    def read_char_nonblocking():
        # Check if stdin has data ready to read (timeout=0 makes it non-blocking)
        # you still need to press Enter for the character to be read
        rlist, _, _ = select.select([sys.stdin], [], [], 0)
        if rlist:
            return sys.stdin.read(1)
        return None

    def update_clock(pipeline, tracks: list[str]) -> bool:
        """Update the clock in the status bar."""
        if pipeline.state_is_stopped():
            if not tracks:
                print("No more files to play. Exiting...")
                return False
            else:
                track = tracks.pop(0)
                pipeline.play_url(
                    Gst.filename_to_uri(os.path.abspath(track)))
                print("=" * 80 + "\n")
                print(f"New video {track} left: {len(tracks)}\n")
                print("=" * 80 + "\n")

        position = pipeline.query_position_nano()
        duration = pipeline.query_duration_nano()
        if position is not None and duration is not None:
            print(
                f"Current offset: {position / 1e9:.1f} / {duration / 1e9:.1f}  "
                f"Speed: {pipeline.playback_rate:.2f}x", end="\r")
        else:
            print("No video playing.")
        return True

    if len(sys.argv) < 2:
        print(
            "Usage: python video_player.py <path_to_video_file> [more files...]")
        print("Controls: u/d speed up/slow down by 2%; f/b seek; p pause; n next; q quit")
        print("Playback speed resets to normal for each new file.")
        sys.exit(1)

    videos = sys.argv[1:]
    pipeline = MediaPipeline(lambda msg: print(msg),
                             lambda tag, value: print(f"TAG {tag}: {value}"))
    while update_clock(pipeline, videos):
        time.sleep(0.1)
        c = read_char_nonblocking()
        if c == "n":
            pipeline.stop()
        elif c == "r":
            if pipeline.replay_gain:
                pipeline.disable_replay_gain()
            else:
                pipeline.enable_replay_gain()
        elif c == "p":
            pipeline.toggle_pause_play()
        elif c == "f":
            pipeline.seek_relative_nano(1000000000)
        elif c == "b":
            pipeline.seek_relative_nano(-1000000000)
        elif c in ("u", "d"):
            if not pipeline.change_playback_rate(1.02 if c == "u" else 0.98):
                print("Could not change playback speed.")
        elif c == "q":
            break
    pipeline.stop_pipeline()
    loop.stop_loop()
