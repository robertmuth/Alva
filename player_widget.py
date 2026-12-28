#!/usr/bin/env python3

"""Audio player widget with track info, progress bar, and playback controls."""

import argparse
import os
import logging
import dataclasses
from typing import Callable, Any
import time
import threading

import PIL.Image
import PIL.ImageDraw
#
import textual
import textual.widget
import textual.app
import textual.events
import textual.containers
import textual_image.renderable
import textual_image.widget
#
import media_player
import tui_util
import metadata_cache


@dataclasses.dataclass
class TrackParameter:
    url: str
    description: str
    range: tuple[int, int] | None = None
    envelope: list[tuple[int, float]] | None = None


def clamp(val, min_val, max_val):
    return max(min_val, min(val, max_val))


def _ImageFromRmsValues(values: list[float]) -> PIL.Image.Image:
    image = PIL.Image.new("1", (len(values), 48), 0)
    draw = PIL.ImageDraw.Draw(image)
    max_value = max(values)
    for x, value in enumerate(values):
        # height = round(min(max(value, 0), 1) * image.height)
        height = round(max(value, 0) / max_value * image.height)
        middle = image.height // 2
        if height:
            draw.line((x, middle - height // 2, x,
                      middle + height // 2 - 1), fill=1)
    return image


def _ExtractRmsValues(filename: str, interval_nano: int) -> list[float]:
    condition = threading.Condition()
    values: list[float] = []
    pipeline = media_player.StartPipelineForRmsValues(
        filename, interval_nano, values, condition)
    with condition:
        condition.wait(timeout=2.0)
    return values


def _GetRmsValues(filename: str) -> list[float]:
    nano_duration = media_player.GetTrackLengthNano(filename)
    interval = nano_duration // 1000
    return _ExtractRmsValues(filename, interval)


EMPTY_PIL_IMAGE = PIL.Image.new("RGB", (1, 1))


class SeekProgressBar(textual.widgets.ProgressBar):
    DEFAULT_CSS = """
    SeekProgressBar > Bar {
        dock: bottom;
        width: 100%;
    }

    SeekProgressBar >  Bar > .bar--bar {
        width: 100%;
    }

    SeekProgressBar {
          height: 4;
    }
    """

    def __init__(self, seek_to: Callable[[float], None], **kwargs):
        super().__init__(**kwargs)
        self._seek_to = seek_to
        self._background_image = textual_image.renderable.Image(
            EMPTY_PIL_IMAGE, width="100%", height=2)

    def render(self) -> textual.app.RenderResult:
        return self._background_image

    def set_rms_values(self, point: list[float]) -> None:
        image = _ImageFromRmsValues(point)
        background_image = textual_image.renderable.Image(
            image, width="100%", height=3)
        self._background_image.cleanup()
        self._background_image = background_image
        self.refresh()

    def on_unmount(self) -> None:
        self._background_image.cleanup()

    def set_progress_to(self, progress: float) -> None:
        self.progress = progress

    def on_click(self, event: textual.events.Click) -> None:
        x = event.screen_x - self.region.x
        self._seek_to(clamp(x / max(1, self.size.width - 1), 0, 1))
        event.stop()


class PlayerWidget(textual.widget.Widget):
    """Audio player widget: logs, progress bar and playback control."""

    DEFAULT_CSS = """
    #description {
        text-style: bold;
    }

    #playback-status {
        width: 100%;
        height: 1;
    }

    #progress {
        width: 1fr;
        align: left middle;
        max-width: 280;
    }

    #status {
        width: 20;
    }

    #cover {
        /* cells tend to have a 1:2 aspect ratio */
        width: 10;
        height: 5;
    }
    """

    def __init__(self, next_track_cb: Callable[[], TrackParameter | None], message_logger,
                 tagging_reporter, **kwargs):
        super().__init__(**kwargs)
        self._pipeline = media_player.MediaPipeline(message_logger,
                                                    tagging_reporter)
        self._progress = SeekProgressBar(
            self.seek_for_progress_bar,
            total=100, show_percentage=False, show_eta=False, id="progress")
        self._status = textual.widgets.Label("", id="status")
        self._description = textual.widgets.Label("", id="description")
        self._current_track_filename = None
        self._current_track_description = ""
        self._next_track_cb = next_track_cb
        self._next_track_cache: TrackParameter | None = None
        self._last_non_progress_status_update = time.time()
        self._cover = textual_image.widget.Image(EMPTY_PIL_IMAGE, id="cover")

    def compose(self) -> textual.app.ComposeResult:
        """Create child widgets for the player."""
        with textual.containers.Horizontal(id="h"):
            with textual.containers.Vertical(id="v"):
                with textual.containers.Horizontal(id="playback-status"):
                    yield self._status
                    yield self._description
                yield self._progress
            yield self._cover

    def _set_status(self, message: str, progress: bool = False) -> None:
        if progress:
            if time.time() - self._last_non_progress_status_update < 2:
                return
        else:
            self._last_non_progress_status_update = time.time()
        self._status.update(message)

    def seek_for_progress_bar(self, rel_pos: float) -> None:
        duration = self._pipeline.query_duration_nano()
        if duration is None:
            logging.info("Duration is not available - no song playinh?")
            return
        pos = rel_pos * self._pipeline.query_duration_nano()
        self.seek_to_nano(int(pos))

    def play_track_now(self, track: TrackParameter) -> None:
        self._pipeline.stop()
        self._next_track_cache = track

    def action_next_track(self) -> None:
        self._set_status("Skipping Song")
        self._pipeline.stop()

    def action_seek_backward(self) -> None:
        if not self._pipeline.seek_relative_nano(-1_000_000_000):
            self._set_status("Backward seek failed")

    def action_seek_forward(self) -> None:
        if not self._pipeline.seek_relative_nano(1_000_000_000):
            self._set_status("Forward seek failed")

    def seek_to_nano(self, position: int) -> bool:
        accepted = self._pipeline.seek_absolute_nano(position)
        if not accepted:
            self._set_status("Seek failed")
        return accepted

    def action_pause_play(self) -> None:
        """Toggle between playing and paused states."""
        if self._pipeline.toggle_pause_play():
            self._set_status("Playing")
        else:
            self._set_status("Paused")

    def action_toggle_replay_gain(self) -> None:
        """Toggle ReplayGain."""
        if self._pipeline.toggle_replay_gain():
            self._set_status("ReplayGain on")
        else:
            self._set_status("ReplayGain off")

    def _update_ui(self, description: str, position: float, duration: float):
        self._description.update(description)
        if duration >= 0:
            self._progress.set_progress_to(clamp(position / duration * 100, 0,
                                                 100) if duration > 0 else 0)

            rpgain = "[b]RG[/b] " if self._pipeline.replay_gain else ""
            self._set_status(
                f"{rpgain}{position / 1e9:.1f} / {duration / 1e9:.1f}", True)
        else:
            self._progress.set_progress_to(0)
            self._set_status("", True)

    def update_clock(self) -> None:
        """Update the clock in the status bar.

        Called periodiacally - see on_mount for the interval setup.
        """
        # logging.info("update_clock %s", self._pipeline._get_state())
        if self._pipeline.state_is_stopped():
            track = self._next_track_cache
            self._next_track_cache = None
            if track is None:
                track = self._next_track_cb()

            if track is None:
                self._update_ui("no more files to play", -1, -1)
                self._pipeline.stop_pipeline()
                return

            self._current_track_filename = track.url
            self._current_track_description = track.description
            self._pipeline.play_url("file://" + os.path.abspath(track.url),
                                    track.range, track.envelope)
            points = _GetRmsValues(track.url)
            self._progress.set_rms_values(points)
            #
            img = metadata_cache.LoadCoverArtEmbedded(track.url)
            if img is None:
                img = metadata_cache.LoadCoverArtDirectory(track.url)
            if img is None:
                img = EMPTY_PIL_IMAGE
            self._cover.image = img
            # self._set_status(f"New song {url}")

        position = None
        duration = None
        if self._pipeline.state_is_playing() or self._pipeline.state_is_paused():
            position = self._pipeline.query_position_nano()
            duration = self._pipeline.query_duration_nano()

        if position is not None and duration is not None:
            self._update_ui(self._current_track_description,
                            position, duration)
            # HACK: manually stop the pipeline if the song has reached its end
            # logging.info("Position: %s, Duration: %s", position, duration)
            if duration - position < 10000:  # less than 10ms remaining
                # usually the pipeline gets stopped automatically when the song ends
                self._pipeline.stop()
        else:
            self._update_ui("No audio playing.", -1, -1)

    def on_unmount(self) -> None:
        """Stop the pipeline when the widget is removed."""
        self._pipeline.stop_pipeline()

    def on_mount(self) -> None:
        self.update_clock()
        # call update_clock at 0.1s intervals
        self.set_interval(0.1, self.update_clock)


if __name__ == "__main__":
    import argparse
    #
    import metadata
    import logger_widget
    import client

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")
    args = parser.parse_args()

    class Songlist:
        def __init__(self, uris: list[str]):
            self.uris = uris

        def pop(self) -> TrackParameter | None:
            if self.uris:
                filename = self.uris.pop(0)
                return TrackParameter(filename, os.path.basename(filename))
            return None

        def __len__(self) -> int:
            return len(self.uris)

    logging.basicConfig(level=logging.INFO)
    _server = client.Client(args.host)
    _tracks = _server.TracksRead([])
    _SONG_DB = {t[metadata.FILENAME]: t for t in _tracks}
    _FILENAMES = list(_SONG_DB.keys())
    _SONG_LIST = Songlist(_FILENAMES)

    class AudioPlayerScreen(textual.screen.Screen):
        DEFAULT_CSS = """
            PlayerWidget {
                height: 4;
            }

            #log-container {
                layout: horizontal;
                height: 1fr;
            }

            #log-left, #log-right {
                width: 1fr;
            }
        """

        BINDINGS = [("n", "next_song", "Skip To Next Song"),
                    ("p", "pause_play", "Pause/Play"),
                    ("control+left", "seek_backward", "Seek Back 1s"),
                    ("control+right", "seek_forward", "Seek Forward 1s"),
                    tui_util.NoShow("g", "toggle_replay_gain", "Toggle ReplayGain")]

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._next_song = _SONG_LIST.pop
            self._logleft = None
            self._logright = None
            self._player = None

        def _log_message_cb(self, message: str) -> None:
            # logging here causes weird use freezes
            # logging.info(message)
            self._logleft.write(message + "\n")

        def _tag_reporter_cb(self, tag: str, value: str) -> None:
            if tag == "title":
                tag = "\n" + tag
            self._logright.write(f"{tag}: {value}\n")

        def compose(self) -> textual.app.ComposeResult:
            with textual.containers.Container(id="log-container"):
                self._logleft = textual.widgets.Log(id="log-left")
                yield self._logleft
                self._logright = textual.widgets.Log(id="log-right")
                yield self._logright
            self._player = PlayerWidget(
                self._next_song, self._log_message_cb, self._tag_reporter_cb)
            yield self._player
            yield textual.widgets.Footer()

        def action_next_song(self) -> None:
            self._player.action_next_track()

        def action_pause_play(self) -> None:
            self._player.action_pause_play()

        def action_seek_backward(self) -> None:
            self._player.action_seek_backward()

        def action_seek_forward(self) -> None:
            self._player.action_seek_forward()

        def action_toggle_replay_gain(self) -> None:
            self._player.action_toggle_replay_gain()

        def action_toggle_dark(self) -> None:
            """An action to toggle dark mode."""
            self.theme = (
                "textual-dark" if self.theme == "textual-light" else "textual-light"
            )

    class AudioPlayer(textual.app.App):
        SCREENS = {
            "logger": logger_widget.LoggerScreen,
            "player": AudioPlayerScreen
        }

        BINDINGS = [("f9", "show_logger", "Logger")]

        def on_mount(self) -> None:
            self.push_screen("logger")
            self.pop_screen()
            self.push_screen("player")

        def action_show_logger(self) -> None:
            if not isinstance(self.screen, logger_widget.LoggerScreen):
                self.push_screen("logger")

    loop = media_player.GstBackgroundLoop()
    my_app = AudioPlayer()
    my_app.run()
    loop.stop_loop()
