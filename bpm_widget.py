"""BPM widget for measuring and editing the BPM of a track."""
from collections import deque
import logging
from time import monotonic
#
import mutagen
import textual.app
import textual.binding
import textual.containers
import textual.screen
import textual.widgets


class BpmScreen(textual.screen.ModalScreen[bool]):
    BINDINGS = [
        textual.binding.Binding("space", "tap", "Tap", priority=True),
        textual.binding.Binding("enter", "save", "Save", priority=True),
        textual.binding.Binding("escape", "cancel", "Cancel", priority=True),
    ]

    DEFAULT_CSS = """
    BpmScreen {
        align: center middle;
    }
    BpmScreen > #bpm-dialog {
        width: 60%;
        max-width: 90%;
        height: auto;
        border: round $primary;
        padding: 1 2;
    }
    """

    HELP = """Measure and edit the BPM of a track manually by tapping the
    spacebar along with the beat"""

    def __init__(self, filename: str):
        super().__init__()
        self._filename = filename
        audio = mutagen.File(filename, easy=True)
        if audio is None:
            raise ValueError(f"Unsupported or unrecognized file: {filename}")
        self._original = list(audio.get("bpm", []))
        self._taps: deque[float] = deque(maxlen=10)
        self._bpm: float | None = None

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical(id="bpm-dialog"):
            original = ", ".join(str(value) for value in self._original)
            yield textual.widgets.Label(f"Original BPM: {original or 'Not set'}")
            yield textual.widgets.Label("Current BPM: --", id="bpm-current")
            yield textual.widgets.Label("", id="bpm-status")
            yield textual.widgets.Footer()

    def on_mount(self) -> None:
        self.query_one("#bpm-dialog").border_title = self._filename

    def action_tap(self) -> None:
        now = monotonic()
        if self._taps and now <= self._taps[-1]:
            self.query_one("#bpm-status", textual.widgets.Label).update(
                "Could not measure the tap interval")
            return
        self._taps.append(now)
        if len(self._taps) >= 2:
            self._bpm = 60 * (len(self._taps) - 1) / \
                (self._taps[-1] - self._taps[0])
            self.query_one("#bpm-current", textual.widgets.Label).update(
                f"Current BPM: {self._bpm:.1f}")
            self.query_one("#bpm-status", textual.widgets.Label).update("")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_save(self) -> None:
        status = self.query_one("#bpm-status", textual.widgets.Label)
        if self._bpm is None:
            status.update("Tap at least twice before saving")
            return
        bpm = round(self._bpm)
        if not 1 <= bpm <= 65535:
            status.update("Measured BPM must be between 1 and 65535")
            return
        try:
            audio = mutagen.File(self._filename, easy=True)
            if audio is None:
                raise ValueError("Unsupported or unrecognized file")
            if list(audio.get("bpm", [])) != self._original:
                raise ValueError("BPM was changed outside the editor")
            if self._original == [str(bpm)]:
                self.dismiss(False)
                return
            if audio.tags is None:
                audio.add_tags()
            audio["bpm"] = [str(bpm)]
            audio.save()
        except (OSError, ValueError, KeyError, TypeError, NotImplementedError,
                mutagen.MutagenError) as error:
            logging.exception("Cannot save BPM for %s", self._filename)
            status.update(f"Cannot save BPM: {error}")
            return
        self.dismiss(True)
