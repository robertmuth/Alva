#!/usr/bin/env python3
import logging
from typing import Any
import re

#
import textual
import textual.widgets
import textual.app
import textual.containers

#
import client
import input_widget
import track_browser
import player_widget
import metadata
import media_player
import query_metainfo
import layout
import tui_util


#CORTINA_LENGTH = 24.0
CORTINA_LENGTH = None

def _MakeTrackParameters(filename: str, rec: list[Any], cortina_length: float | None) -> player_widget.TrackParameter:
    range = None
    envelope = None
    if cortina_length is not None:
        comment = rec[metadata.COMMENT]
        if comment:
            m = re.search(r"cortina:([0-9.]+)", comment)
            if m:
                start = int(float(m.group(1)) * 1e9)
                end = start + int(cortina_length * 1e9)
                range = (start, end)
                envelope = []
                if start == 0:
                    envelope.append((start, 0.0))
                    envelope.append((start + int(1e9), 1.0))
                envelope.append((end - int(4e9), 1.0))
                envelope.append((end, 0.0))
    return player_widget.TrackParameter(
        filename, f"{rec[metadata.TITLE]} - {rec[metadata.ARTIST]}",
        range, envelope)


class TrackBrowserWithPlayerScreen(textual.screen.Screen):
    DEFAULT_CSS = """
            #player {
                height: 5;
            }

            #track-browser {
                height: 1fr;
            }

            """
    HELP = """# help message for Track Browser with Player

## Playback

    Press the 'enter' key to play the current track.
    When the track is finished, it will automatically proceed to the next track.
    The 'n' key will advance to the next track right away, 'p' will pause or unpause playback.

    'alt+left' will seek backward by 1 second.

    'alt+right' will seek forward by 1 second.

## Editing a Playlist

    By default the playlist is write protected. You can toggle the writable state
    using the 'w' key. Toggling a 'dirty' writable state will prompt you to save changes.

    You will also be prompted to save changes if you exit the screen via the 'escape' key.

    You can modify the playlist with 'control+c' to copy and 'control+v' to paste tracks.
    Copying works across different playlists opened in different windows as well.
    'shift+up' and 'shift+down' to move tracks within the playlist.

    Note:Sorting does not count as modifying the playlist.

## Deleting Tracks

    Press 'D' to move marked tracks to the trash after confirmation.
    Tracks in present in other playlists cannot be deleted.

## Changing the table Layout

TODO

## Searching and Filtering Tracks

    You can search and filter tracks using the query input. The query mode can be set to 'mark', 'unmark', or 'filter'.
    In 'mark' mode, matching tracks will be marked. In 'unmark' mode, matching tracks will be unmarked.
    In 'filter' mode, only matching tracks will be displayed.

    Use the 'up' and 'down' arrow keys to navigate through the query history.


    """ + query_metainfo.__doc__

    BINDINGS = [
        ("n", "next_track", "Next Song"),
        ("p", "pause_play", "(Un)Pause"),
        tui_util.NoShow("alt+left", "seek_backward", "RWD 1s"),
        tui_util.NoShow("alt+right", "seek_forward", "FWD 1s"),
        tui_util.NoShow("g", "toggle_replay_gain", "Toggle ReplayGain"),
        ("escape", "quit", "Back"),
    ]

    def __init__(self, data_provider: track_browser.DataProvider,
                 active_playlist: track_browser.ActivePlaylist | None,
                 layout: layout.Layout,
                 clipboard: track_browser.tui_util.Clipboard,
                 query_db: input_widget.QueryDB,
                 **kwargs):
        super().__init__(**kwargs)
        self._data_provider = data_provider
        self._layout = layout
        self._clipboard = clipboard

        self._player = player_widget.PlayerWidget(
            self._next_track_cb, self._log_message_cb, self._tag_reporter_cb, id="player")
        self._track_browser = track_browser.TrackBrowser(
            self._data_provider, active_playlist, self._layout, self._clipboard,
            query_db,
            id="track-browser")

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical():
            yield self._player
            yield self._track_browser
        yield textual.widgets.Footer()

    # Note: we need both on_mount and on_screen_resume otherwise we trigger some
    # strange performance issue
    def on_mount(self) -> None:
        self._track_browser.refresh_table()

    def on_screen_resume(self) -> None:
        self._track_browser.refresh_table()

    def change_layout(self, layout: layout.Layout) -> None:
        self._track_browser.change_layout(layout)

    def _next_track_cb(self) -> player_widget.TrackParameter | None:
        sb: track_browser.TrackBrowser = self._track_browser
        index = sb.get_playing_index()
        if index is None:
            return None
        index = index + 1
        filename, _, _ = sb.get_row(index)
        if not filename:
            return None
        sb.set_playing_index(index)
        rec = self._data_provider.get_metadata_for_track(filename)
        return _MakeTrackParameters(filename, rec, CORTINA_LENGTH)

    def _log_message_cb(self, message: str) -> None:
        # logging.info(message + "\n")
        pass

    def _tag_reporter_cb(self, tag: str, value: str) -> None:
        pass

    def on_data_table_row_selected(self, _event: textual.widgets.DataTable.RowSelected) -> None:
        """Handle row selection in the data table."""
        logging.info("Play track action triggered")
        sb: track_browser.TrackBrowser = self._track_browser
        index = sb.get_current_index()
        if index is None:
            return
        filename, _, _ = sb.get_row(index)
        sb.set_playing_index(index)
        rec = self._data_provider.get_metadata_for_track(filename)
        self._player.play_track_now(_MakeTrackParameters(filename, rec, CORTINA_LENGTH))

    def action_next_track(self) -> None:
        self._player.action_next_track()

    def action_pause_play(self) -> None:
        self._player.action_pause_play()

    def action_seek_backward(self) -> None:
        self._player.action_seek_backward()

    def action_seek_forward(self) -> None:
        self._player.action_seek_forward()

    def action_toggle_replay_gain(self) -> None:
        self._player.action_toggle_replay_gain()

    def clean_exit_check(self) -> None:
        self._track_browser.clean_exit_check()

    def action_quit(self) -> None:
        self.dismiss()
        self.clean_exit_check()


if __name__ == "__main__":
    import logger_widget
    import argparse
    #
    import layout_editor_widget

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")

    args = parser.parse_args()

    gServer = client.connect(args.host)
    gLayoutCorpus = None

    gLayoutCorpus = layout.LayoutCorpus(gServer)

    class _App(textual.app.App):
        SCREENS = {
            "logger": logger_widget.LoggerScreen,
        }

        BINDINGS = [
            ("f9", "show_logger", "Logger")
        ]

        def on_mount(self) -> None:
            self.push_screen("logger")
            self.pop_screen()

        def on_ready(self) -> None:
            self.push_screen(TrackBrowserWithPlayerScreen(
                track_browser.DataProvider(gServer), None,
                layout.DEFAULT_LAYOUT,
                track_browser.tui_util.Clipboard(gServer),
                input_widget.QueryDB(gServer)))

        def on_edit_column_layout(self, message: track_browser.EditColumnLayout) -> None:
            def handle_result(result):
                if result is not None:
                    logging.info("Layout editor returned: %s", result)

            self.push_screen(layout_editor_widget.LayoutEditorScreen(
                gLayoutCorpus, message.layout_name), handle_result)

        def action_show_logger(self) -> None:
            if not isinstance(self.screen, logger_widget.LoggerScreen):
                self.push_screen("logger")

    loop = media_player.GstBackgroundLoop()
    app = _App()
    app.run()
    loop.stop_loop()
