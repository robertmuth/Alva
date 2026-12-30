#!/usr/bin/env python3
"""Experimental Audio waveform visualization widget."""
import PIL.Image
import PIL.ImageDraw

#
from textual.app import App, ComposeResult
from textual.widget import Widget
from textual.widgets import Header, Footer
from textual_image.widget import Image

#

import media_player
import time
import threading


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


def MakeWaveform(filename) -> PIL.Image.Image:
    condition = threading.Condition()

    print(f"Processing: {filename}")
    start = time.perf_counter()
    nano_duration = media_player.GetTrackLengthNano(filename)
    elapsed = time.perf_counter() - start
    print(f"Elapsed time for track duration calculation: {elapsed}")
    print(f"Track duration (nano): {nano_duration}")

    interval = nano_duration // 1000

    start = time.perf_counter()

    values = []
    pipeline = media_player.StartPipelineForRmsValues(
        filename, interval, values, condition)
    with condition:
        condition.wait(timeout=2.0)
    elapsed = time.perf_counter() - start
    print(f"Elapsed time for pipeline execution: {elapsed}")
    print(len(values))

    if not values:
        raise ValueError("No waveform values were collected")
    return _ImageFromRmsValues(values)


EMPTY_PIL_IMAGE = PIL.Image.new("RGB", (1, 1))


class AudioToolApp(App[None]):
    BINDINGS = [
        ("space", "next", "Next"),
        ("escape", "quit", "Quit"),
    ]

    def __init__(self, filenames, **kwargs):
        self.filenames = filenames
        super().__init__(**kwargs)
        self._image = Image(EMPTY_PIL_IMAGE, id="main-img")

    def compose(self) -> ComposeResult:
        yield self._image
        # yield Footer()

    def on_mount(self) -> None:
        self.action_next()

    def action_next(self) -> None:
        if not self.filenames:
            self.notify("No more files", severity="warning")
            return
        filename = self.filenames.pop()
        self._image.image = MakeWaveform(filename)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python3 audio_tool.py <path_to_audio_file>+")
        exit(1)

    loop = media_player.GstBackgroundLoop()
    app = AudioToolApp(sys.argv[1:])
    app.run()
    loop.stop_loop()
