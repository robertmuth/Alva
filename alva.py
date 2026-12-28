#!/usr/bin/env python3
"""Audio Player Application


"""

import logging
import argparse

#
import membership_widget
import textual
import textual.widgets
import textual.app
import textual.binding
import textual.containers
import textual.events
import textual.logging
import textual.screen


#
import client
import input_widget
import playlist_browser
import track_browser
import track_browser_with_player
import tui_util
import layout
import metadata
import layout_editor_widget
import logger_widget
import membership_widget
import media_player


gServer = None
gDataProvider = None
gQueryDB = None
gLayoutCorpus = None


class _HelpScreen(textual.screen.ModalScreen):
    BINDINGS = [
        ("escape", "dismiss", "Close"),
        ("f1", "dismiss", "Close"),
    ]

    DEFAULT_CSS = """
    _HelpScreen {
        align: center middle;
    }
    _HelpScreen > Vertical {
        width: 80%;
        height: 80%;
        border: round $primary;
        background: $surface;
    }
    _HelpScreen VerticalScroll {
        padding: 1 2;
    }
    """

    def __init__(self, content: str, bindings: list[tuple[str, str]]):
        super().__init__()
        self._content = content
        self._bindings_list = bindings

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical():
            with textual.containers.VerticalScroll():
                yield textual.widgets.Markdown(self._content)
                yield textual.widgets.Markdown(
                    "## Key bindings\n" + "\n".join(
                        f"* {key}: {description}" for key, description in self._bindings_list)
                )
            yield textual.widgets.Footer()


class _LayoutEditorScreen(textual.screen.Screen):
    def compose(self) -> textual.app.ComposeResult:
        yield layout_editor_widget.LayoutEditor()


class App(textual.app.App):
    CSS = """

    DataTable {
        & > .datatable--cursor {
            background: #8b3a3a;
            color: white;
        }

        &:focus > .datatable--cursor {
            background: red;
        }
    }
    """

    SCREENS = {
        "logger": logger_widget.LoggerScreen,
    }

    BINDINGS = [
        ("f1", "show_help", "Help"),
        tui_util.NoShow("f9", "show_logger", "Logger"),
        tui_util.NoShow("f8", "refresh_server", "Refresh Server Info"),
    ]

    def action_show_help(self) -> None:
        logging.info("Showing help for current screen %s", self.screen)

        current_screen = self.screen
        if not hasattr(self.screen, "HELP") or self.screen.HELP is None:
            return
        bindings = [
            (active.binding.key_display or key,
             active.binding.description or active.binding.action)
            for key, active in sorted(current_screen.active_bindings.items())
            if active.enabled
        ]
        self.push_screen(_HelpScreen(current_screen.HELP, bindings))

    def action_show_logger(self) -> None:
        if isinstance(self.screen, logger_widget.LoggerScreen):
            self.screen.dismiss()
        else:
            self.push_screen("logger")

    def on_mount(self) -> None:
        self.push_screen("logger")
        self.pop_screen()

    def on_ready(self) -> None:
        logging.info("App is ready")
        if args.mode == "playlists":
            self.push_screen(playlist_browser.PlaylistBrowserScreen(gServer))
        else:
            gDataProvider.playlist = None
            self.push_screen(track_browser_with_player.TrackBrowserWithPlayerScreen(
                gDataProvider, gLayoutCorpus.default_layout(),
                tui_util.Clipboard(gServer), gQueryDB))

    def action_show_message(self) -> None:
        logging.info("Show message action triggered")

    def action_refresh_server(self) -> None:
        gServer.RefreshTracks()
        logging.info("Refreshed server info")

    def on_open_member_playlist(self, message: membership_widget.OpenMemberPlaylist) -> None:
        logging.info("Opening member playlist: %s, track: %s",
                     message.playlist, message.track)
        active_playlist = track_browser.ActivePlaylist(message.playlist,
                                                       {message.track})
        dp = track_browser.DataProvider(gServer)
        dp.playlist = message.playlist
        self.app.push_screen(track_browser_with_player.TrackBrowserWithPlayerScreen(
            dp, active_playlist, gLayoutCorpus.default_layout(),
            tui_util.Clipboard(gServer), gQueryDB))

    def on_open_playlist(self, message: playlist_browser.OpenPlaylist) -> None:
        logging.info("Opening playlist: %s", message.playlist)
        pl = message.playlist
        if pl == metadata.PSEUDO_PLAYLIST:
            pl = None
            active_playlist = None
        else:
            active_playlist = track_browser.ActivePlaylist(pl, set())

        gDataProvider.playlist = pl
        # gDataProvider.refresh_data()
        self.app.push_screen(track_browser_with_player.TrackBrowserWithPlayerScreen(
            gDataProvider, active_playlist, gLayoutCorpus.default_layout(),
            tui_util.Clipboard(gServer), gQueryDB))

    def on_edit_column_layout(self, message: track_browser.EditColumnLayout) -> None:
        def handle_result(result):
            if result is not None:
                self.screen.change_layout(gLayoutCorpus.get(result))

        self.push_screen(layout_editor_widget.LayoutEditorScreen(
            gLayoutCorpus, message.layout_name), handle_result)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        handlers=[textual.logging.TextualHandler()],
                        )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")
    parser.add_argument("--mode", default="playlists")
    loop = media_player.GstBackgroundLoop()
    args = parser.parse_args()
    gServer = client.Client(args.host)
    gDataProvider = track_browser.DataProvider(gServer)
    gQueryDB = input_widget.QueryDB(gServer)

    gLayoutCorpus = layout.LayoutCorpus(gServer)

    app = App()
    try:
        app.run()
    finally:
        loop.stop_loop()
