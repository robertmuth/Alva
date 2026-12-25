"""Logger widget for viewing application logs."""
import logging
#
import textual
import threading
import textual.widgets
import textual.containers
import textual.app
import textual.screen

#
import tui_util

class LoggerScreen(textual.screen.Screen, inherit_bindings=False):
    BINDINGS = [
        ("escape", "quit", "Quit Logger"),
    ]

    HELP = "View application logs"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._log: None | textual.widgets.Log = None
        self._handler: logging.Handler | None = None

    def action_quit(self) -> None:
        self.app.pop_screen()

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Container(id="log-container"):
            self._log = textual.widgets.Log(id="log")
            yield self._log
        yield textual.widgets.Footer()

    def on_mount(self) -> None:
        self._register_logger()

    def on_unmount(self) -> None:
        self._unregister_logger()

    def _log_message(self, message: str) -> None:
        self._log.write_line(message)

    def _emit(self, message: str) -> None:
        # Logging may happen on other threads (e.g. GStreamer callbacks).
        if threading.get_ident() == self.app._thread_id:
            self._log_message(message)
        else:
            self.app.call_from_thread(self._log_message, message)

    def _unregister_logger(self) -> None:
        if self._handler is not None:
            logging.getLogger().removeHandler(self._handler)
            self._handler = None

    def _register_logger(self) -> None:
        """Redirect all logging messages to this logger's Log widget."""
        if self._handler is not None:
            return

        screen = self

        class _Handler(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                try:
                    screen._emit(self.format(record))
                except Exception:
                    self.handleError(record)

        self._handler = _Handler()
        self._handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        # Plain stream handlers write to the terminal and would corrupt the TUI.
        for h in list(root.handlers):
            if type(h) is logging.StreamHandler:
                root.removeHandler(h)
        root.addHandler(self._handler)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    class _App(textual.app.App):
        SCREENS = {
            "logger": LoggerScreen,
        }

        def on_mount(self) -> None:
            self.push_screen("logger")
            logging.info("app mounted")

        def on_ready(self) -> None:
            logging.info("app eady")

        BINDINGS = [
            ("m", "test_log", "Log something")
        ]

        def action_test_log(self) -> None:
            logging.info("Test log message")

    app = _App()
    app.run()
