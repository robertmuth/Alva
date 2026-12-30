#!/usr/bin/env python3
"""Playlist browser widget for managing playlists."""
import logging
import datetime
import json
import urllib.error
from typing import Any
#
import textual
import textual.widget
import textual.screen
import textual.widgets
import textual.app
import textual.containers
import textual.message
import rich.text

#
import client
import metadata
import tui_util


class OpenPlaylist(textual.message.Message):
    def __init__(self, playlist: str) -> None:
        self.playlist = playlist
        super().__init__()


class RenamePlaylistScreen(textual.screen.ModalScreen[str | None]):
    DEFAULT_CSS = """
    RenamePlaylistScreen { align: center middle; }
    RenamePlaylistScreen > Vertical {
        width: 60; height: auto; border: round $primary; padding: 1 2;
        background: $surface;
    }
    """
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, server: client.Client, old_name: str | None):
        super().__init__()
        self._server = server
        self._old_name = old_name
        self._status = textual.widgets.Label("", id="status")

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical():
            action = "Rename" if self._name is not None else "Create"
            yield textual.widgets.Label(f"{action} playlist (Enter to save)")
            yield textual.widgets.Input(value=self._name or "", id="playlist-name")
            yield self._status
            yield textual.widgets.Footer()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: textual.widgets.Input.Submitted) -> None:
        new_name = event.value.strip()
        if not new_name:
            self._status.update("Playlist name cannot be empty")
            return
        if new_name == self._name:
            self.dismiss(None)
            return
        try:
            if self._name is None:
                self._server.PlaylistCreate(new_name)
            else:
                self._server.PlaylistRename(self._name, new_name)
        except (client.ClientError, urllib.error.URLError, OSError) as error:
            action = "create" if self._name is None else "rename"
            logging.exception("Cannot %s playlist %s", action, new_name)
            self._status.update(f"Cannot {action} playlist: {error}")
            return
        self.dismiss(new_name)


COLUMN_LAYOUT = [
    ("Name", 50),
    ("State", 5),
    ("#Songs", 6),
    ("#Missing", 8),
    ("Duration", 10),
    ("Size/MB", 10)
]

PLAYLIST = list[str]


def _partition_playlists(playlists: list[PLAYLIST]) -> list[list[PLAYLIST]]:
    out: list[list[PLAYLIST]] = []
    last_prefix = None
    for pl in playlists:
        assert len(pl) == len(COLUMN_LAYOUT), f"Unexpected row {pl}"
        name = pl[0]
        tokens = name.split(PREFIX_SEP)
        if len(tokens) == 1:
            out.append([pl])
            last_prefix = None
            continue
        prefix = tokens[0]
        if prefix != last_prefix:
            last_prefix = prefix
            out.append([pl])
            continue
        if out:
            out[-1].append(pl)
        else:
            out.append([pl])
    return out


def _Render(pl: list[Any]) -> PLAYLIST:
    name, unlocked, tracks, missing, duration, bytes = pl
    return [name,
            "⚠️" if unlocked else "  ",
            str(tracks),
            str(missing),
            metadata.RenderDurationForDisplay(
                datetime.timedelta(seconds=duration)),
            metadata.RenderSizeForDisplay(bytes)
            ]


PREFIX_SEP = "."


class PlaylistData:
    """Encapsulates the server connection and the playlists fetched from it."""

    def __init__(self, server: client.Client):
        self._server = server
        self._currrent_epoch = -1
        self._folded_prefixes: set[str] = set()
        self._playlists: list[PLAYLIST] = []
        self._partitioned_playlists: list[list[PLAYLIST]] = []

    def toggle_fold(self, prefix: str) -> None:
        prefix = prefix[:-2]
        if prefix in self._folded_prefixes:
            self._folded_prefixes.remove(prefix)
        else:
            self._folded_prefixes.add(prefix)

    def toggle_fold_all(self) -> None:
        all_foldable_prefixes = {
            partition[0][0].split(PREFIX_SEP)[0]
            for partition in self._partitioned_playlists
            if len(partition) > 1
        }
        if len(all_foldable_prefixes) == len(self._folded_prefixes):
            self._folded_prefixes.clear()
        else:
            self._folded_prefixes.update(all_foldable_prefixes)

    def maybe_refresh(self) -> bool:
        """Re-fetch the list of playlist ids from the server."""
        new_epoch = self._server.Epochs()["memberships"]
        logging.info("Checking if playlists need refresh %s -> %s",
                     self._currrent_epoch, new_epoch)
        if new_epoch == self._currrent_epoch:
            return False
        logging.info("Refreshing playlists due to epoch change")
        self._currrent_epoch = new_epoch
        self._playlists = [_Render(pl) for pl in self._server.PlaylistsList()]
        self._partitioned_playlists = _partition_playlists(self._playlists)
        return True

    def get_all(self) -> list[PLAYLIST]:
        """Get all playlist ids starting from the given row, or None if out of range."""
        out = []
        for partition in self._partitioned_playlists:
            assert len(partition) > 0
            if len(partition) == 1:
                pl = partition[0]
                assert len(pl) == len(COLUMN_LAYOUT), f"Unexpected row {pl}"
                out.append([pl[0]] + list(pl))
                continue
            # handle partion header
            prefix = partition[0][0].split(PREFIX_SEP)[0]
            folded = prefix in self._folded_prefixes
            out.append(["", f"{prefix} {'+' if folded else '-'}", "", "", ""])
            if folded:
                continue
            for pl in partition:
                assert len(pl) == len(COLUMN_LAYOUT), f"Unexpected row {pl}"
                name = pl[0]
                short_name = name[len(prefix) + 1:]
                out.append([name, "    " + short_name] + list(pl[1:]))
        return out

    def get_clipboard_tracks(self) -> list[PLAYLIST]:

        tracks = tui_util.Clipboard(self._server).get(
            tui_util.TRACK_ROWS_CLIPBOARD_TAG)
        if not isinstance(tracks, list) or not all(isinstance(t, str) for t in tracks):
            raise ValueError("Invalid row clipboard contents")
        if not tracks:
            raise ValueError("Row clipboard is empty")
        return tracks

    def append_to_playlist(self, playlist_id: str, tracks: list[str]) -> None:
        lock = self._server.PlaylistLock(playlist_id)
        current = self._server.PlaylistRead(playlist_id)
        self._server.PlaylistUpdate(playlist_id, lock, current + tracks)
        self._server.PlaylistUnlock(playlist_id, lock)


class PlaylistBrowserScreen(textual.screen.Screen):
    """A Textual widget for browsing Playlist"""
    DEFAULT_CSS = """
        PlaylistBrowser {
            layout: vertical;
            height: 1fr;
        }

        #query-bar {
            width: 1fr;
        }

        #table {
            height: 1fr;
        }

        #table-container {
            height: 8fr;
        }
        """

    HELP = """# Playlist Browser

Press Ctrl+C to append tracks from the clipboard to the selected unlocked playlist.
"""

    BINDINGS = [
        ("space", "fold", "(Un)Fold Entries"),
        ("a", "fold_all", "(Un)Fold All"),
        ("e", "rename", "Rename Playlist"),
        ("n", "create_new_playlist", "Create New Playlist"),
        ("d", "delete", "Delete Playlist"),
        ("ctrl+v", "append_clipboard", "Append Clipboard"),
    ]

    def __init__(self, server: client.Client, **kwargs):
        """
        Initialize the PlaylistBrowser widget.
        """
        super().__init__(**kwargs)
        self.data = PlaylistData(server)

        self.sort_descending = False
        self._table: textual.widgets.DataTable | None = None
        self._content: list[PLAYLIST] = []

    def update_table(self, preserve_cursor: bool) -> None:
        if preserve_cursor:
            cursor_row = self._table.cursor_row
            if cursor_row is None:
                preserve_cursor = False
            else:
                scroll_offset = self._table.scroll_offset
        self._content = self.data.get_all()
        #
        self._table.clear()
        for pl in self._content:
            is_bolded_line = pl[0] == ""
            cells = []
            for i, c in enumerate(pl):
                if i == 0:
                    c = ""
                style = "bold" if is_bolded_line else ""
                justify = "right" if i >= 2 else None
                c = rich.text.Text(c, style=style, justify=justify)
                cells.append(c)
            self._table.add_row(*cells, key=pl[0] if pl[0] else pl[1])
        if preserve_cursor and cursor_row is not None:
            self._table.move_cursor(row=cursor_row)
            self._table.scroll_to(y=scroll_offset.y, animate=False)

    def _make_table_layout(self) -> textual.widgets.DataTable:
        """Create a DataTable for displaying songs"""
        dt: textual.widgets.DataTable = textual.widgets.DataTable(
            zebra_stripes=True, cursor_type="row", id="playlist_table")

        dt.add_column("", width=1)
        for col_name, width in COLUMN_LAYOUT:
            col_key = dt.add_column(col_name, width=width)
        return dt

    def _refresh(self) -> None:
        """Refresh the playlist browser."""
        if self.data.maybe_refresh():
            self.update_table(preserve_cursor=True)

    def action_fold(self) -> None:
        """Fold the entries in the playlist browser."""
        # Implement the folding logic here
        row = self._table.cursor_row
        pl = self._content[row]
        self.set_status(f"Folded entries, row={row} playlist={pl}")
        if pl[0] == pl[1]:
            self.set_status(f"Nothing to fold")
            return

        while pl[0] != "":
            row = row - 1
            pl = self._content[row]
        scroll = self._table.scroll_offset
        self.data.toggle_fold(pl[1])
        self.update_table(False)
        self._table.move_cursor(row=row)
        # Restore the scroll offset once the rebuilt table has been laid out.
        self._table.scroll_to(y=scroll.y, animate=False)

    def action_fold_all(self) -> None:
        """Fold all playlist groups, or unfold all when they are already folded."""
        if self._table is None:
            return
        self.data.toggle_fold_all()
        self.update_table(self._content)

    def compose(self) -> textual.app.ComposeResult:
        """Yield the query controls and child DataTable that renders the browser rows."""
        yield textual.widgets.Label("Hello, World!", id="header")
        #
        # DataTable need to be wrapped into  Vertical container
        # to avoid a bug in Textual where the table will use too much vertical space
        with textual.containers.Vertical(id="table-container"):
            self._table = self._make_table_layout()

            yield self._table
        yield textual.widgets.Label("Hello, World!", id="status")
        yield textual.widgets.Footer()

    def on_screen_resume(self) -> None:
        logging.info("Playlist browser resumed")
        self._refresh()

    def set_status(self, message: str) -> None:
        self.query_one("#status", textual.widgets.Label).update(message)

    def _get_playlist_under_cursor(self) -> str | None:
        """Get the playlist id of the currently selected row."""
        if self._table is None:
            return None
        row = self._table.cursor_row
        if not 0 <= row < len(self._content):
            return None
        # Fold header rows have an empty playlist id.
        return self._content[row][0] or None

    def on_data_table_row_selected(self, _event: textual.widgets.DataTable.RowSelected) -> None:
        """Handle row selection in the data table."""
        self._get_playlist_under_cursor()
        pl = self._get_playlist_under_cursor()
        if pl is None:
            self.action_fold()
            return
        self.set_status(f"Opening playlist: {pl}")
        self.post_message(OpenPlaylist(pl))

    def action_rename(self) -> None:
        pl = self._get_playlist_under_cursor()
        if pl is None or pl == metadata.PSEUDO_PLAYLIST:
            self.set_status("Select a playlist to rename")
            return

        def renamed(new_name: str | None) -> None:
            if new_name:
                self._refresh()
                self.set_status(f"Playlist renamed to {new_name}")

        self.app.push_screen(RenamePlaylistScreen(
            self.data._server, pl), renamed)

    def action_create_new_playlist(self) -> None:
        def created(name: str | None) -> None:
            if name is not None:
                # a new (empty) playlist does not change membership, so force a refresh
                self._refresh()
                self.set_status(f"Playlist created: {name}")

        self.app.push_screen(RenamePlaylistScreen(
            self.data._server, None), created)

    def action_append_clipboard(self) -> None:
        pl = self._get_playlist_under_cursor()
        if pl is None or pl == metadata.PSEUDO_PLAYLIST:
            self.set_status("Select a playlist to append to")
            return

        try:
            tracks = self.data.get_clipboard_tracks()
        except Exception as error:
            logging.exception("Cannot read row clipboard")
            self.set_status(f"Cannot read row clipboard: {error}")
            return

        try:
            self.data.append_to_playlist(pl, tracks)
        except (client.ClientError, urllib.error.URLError, OSError) as error:
            logging.exception("Cannot append clipboard to playlist %s", pl)
            self.set_status(f"Cannot append clipboard to playlist: {error}")
            return
        self._refresh()
        self.set_status(f"Appended {len(tracks)} tracks to {pl}")

    def action_delete(self) -> None:
        pl = self._get_playlist_under_cursor()
        if pl is None or pl == metadata.PSEUDO_PLAYLIST:
            self.set_status("Select a playlist to delete")
            return

        def confirmed(confirmed: bool | None) -> None:
            if not confirmed:
                return
            try:
                self.data._server.PlaylistDelete(pl)
            except (client.ClientError, urllib.error.URLError, OSError) as error:
                logging.exception("Cannot delete playlist %s", pl)
                self.set_status(f"Cannot delete playlist: {error}")
                return
            self._refresh()
            self.set_status(f"Playlist deleted: {pl}")

        self.app.push_screen(tui_util.ConfirmScreen(), confirmed)


if __name__ == "__main__":
    import logger_widget
    import argparse

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")
    args = parser.parse_args()

    _server = client.Client(args.host)

    class _App(textual.app.App):
        BINDINGS = [
            ("f9", "show_logger", "Logger")
        ]
        SCREENS = {
            "logger": logger_widget.LoggerScreen,
        }

        def on_mount(self) -> None:
            self.push_screen("logger")
            self.pop_screen()

        def on_ready(self) -> None:
            logging.info("ready")
            self.push_screen(PlaylistBrowserScreen(_server))

        BINDINGS = [
            ("f9", "show_logger", "Logger")
        ]

        def action_show_logger(self) -> None:
            if not isinstance(self.screen, logger_widget.LoggerScreen):
                self.push_screen("logger")

        def on_open_playlist(self, message: OpenPlaylist) -> None:
            logging.info("Opening playlist: %s", message.playlist)

    app = _App()
    app.run()
