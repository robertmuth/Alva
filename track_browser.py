"""Track browser for displaying and managing audio tracks."""
from fileinput import filename
from itertools import zip_longest

import asyncio
import textual
import logging
import typing
import datetime
import time
import mutagen
import PIL.Image

#
import textual.widget
import textual.screen
import textual.widgets
import textual.app
import textual.containers
import textual_image.widget

#
import client
import audio_analysis
import bpm_widget
import editor_widget
import input_widget
import metadata_dumper
import tui_util
import layout
import metadata
import metadata_cache
import membership_widget
import media_player
import query_metainfo

ROW_LIMIT = 2000000

USE_FAST_UPDATE_HACK = True


FLAG_MARKED = 1 << 0
FLAG_PLAYING = 1 << 1


class EditColumnLayout(textual.message.Message):
    def __init__(self, layout_name: str) -> None:
        self.layout_name = layout_name
        super().__init__()


CSS = """
    TrackBrowser {
        layout: vertical;
        height: 1fr;
    }

    #query-bar {
        height: 3;
    }

    #query-input {
        width: 1fr;
    }

    #query-mode {
        width: 16;
    }


    #track_table {
        height: 1fr;
    }

"""

_FLAGS_TO_STRING: list[Any] = [
    tui_util.TextLeft(""),
    tui_util.TextLeft(" ■"),
    tui_util.TextLeft("▶ "),
    tui_util.TextLeft("▶■"),
]


class ActivePlaylist:
    def __init__(self, server: client.Client, name: str, pre_marked_tracks: set[str]) -> None:
        self._server = server
        self.playlist = name
        self.lock = -1
        self.pre_marked_tracks = pre_marked_tracks
        self.original_tracks = tracks = self._server.PlaylistRead(
            self.playlist)
        self.current_tracks = tracks.copy()

    def is_writable(self) -> bool:
        return self.lock != -1

    def make_writable(self, force: bool) -> bool:
        if self.lock != -1:
            logging.info("Playlist %s already writable", self.playlist)
            return True

        try:
            if force:
                self.lock = self._server.PlaylistStealLock(
                    self.playlist)
            else:
                self.lock = self._server.PlaylistLock(self.playlist)
            return True
        except Exception as ex:
            logging.error("Failed to make playlist writable: %s", str(ex))
            return False

    def cancel_writable(self) -> bool:
        if self.playlist is None or self.lock == -1:
            return True
        try:
            self._server.PlaylistUnlock(self.playlist, self.lock)
            self.lock = -1
            return True
        except Exception as ex:
            logging.error("Failed to cancel writable: %s", str(ex))
            return False

    def update_playlist(self, tracks: list[str]) -> bool:
        if self.lock == -1:
            logging.error("Cannot update playlist, not writable")
            return False
        try:
            self._server.PlaylistUpdate(
                self.playlist, self.lock, tracks)
            return True
        except Exception as ex:
            logging.error("Failed to update playlist: %s", str(ex))
            return False

    def get_original_tracks(self) -> list[str]:
        return self.original_tracks[:]


class DataProvider:
    def __init__(self, server: client.Client) -> None:
        self._server = server
        self._memberships_epoch = -1
        self._memberships: dict[str, list[str]] = {}
        self._db_epoch = -1
        self._db: dict[str, metadata.TrackRecord] = {}
        self.refresh_data()

    def all_tracks(self) -> list[str]:
        return list(self._db.keys())

    def get_epoch(self) -> tuple[int, int]:
        return self._db_epoch, self._memberships_epoch

    def get_total_duration_and_size(self, tracks: list[str]) -> tuple[datetime.timedelta, int]:
        total_duration = datetime.timedelta()
        total_size = 0
        for t in tracks:
            record = self.get_metadata_for_track(t)
            total_duration += metadata.StrToTimedelta(
                record[metadata.DURATION])
            total_size += record[metadata.FILE_SIZE]
        return total_duration, total_size

    def get_memberships_for_track(self, filename: str) -> list[str]:
        return list(self._memberships.get(filename, []))

    def delete_tracks(self, tracks: list[str]) -> None:
        self._server.TracksDelete(tracks)
        for t in tracks:
            del self._db[t]

    def get_metadata_for_track(self, filename: str) -> metadata.TrackRecord:

        md = self._db.get(filename)
        if md is None:
            md = metadata.INVALID_TRACK[:]
            md[metadata.FILENAME] = filename
            md[metadata.TITLE] = filename
        return md

    def refresh_data(self) -> bool:
        old_db_epoch = self._db_epoch
        old_memberships_epoch = self._memberships_epoch
        new_epoch = self._server.Epochs()
        if new_epoch["tracks"] == old_db_epoch and new_epoch["memberships"] == old_memberships_epoch:
            logging.info("No changes detected, skipping data refresh")
            return False
        start = time.perf_counter()
        #
        tracks = self._server.TracksRead([])
        self._db_epoch = tracks.pop(0)
        self._db = {t[metadata.FILENAME]: t for t in tracks}
        #
        memberships = self._server.MembershipsRead([])
        self._memberships_epoch = memberships.pop(0)
        self._memberships = {t[0]: t[1:] for t in memberships}
        #
        elapsed = time.perf_counter() - start
        logging.info("Data refreshed, total tracks: %d - %s memberships, duration: %.6f seconds",
                     len(self._db),
                     len(self._memberships), elapsed)
        return True

    def refresh_tracks(self, tracks: list[str]):
        result = self._server.TracksReadUncached(tracks)
        result.pop(0)  # Remove the epoch from the returned list
        updated = {t[metadata.FILENAME]: t for t in result}
        self._db.update(updated)
        logging.info("Tracks refreshed: %d", len(updated))

    def get_row_cells(self, track: str, column_list: list[int]) -> list[str]:
        record = self.get_metadata_for_track(track)
        out = []
        for col in column_list:
            if col < metadata.LAST:
                s = record[col]
                if s is None:
                    out.append("")
                    continue
                r = _FIELD_TO_CELL_RENDERER.get(col, _DefaultRenderer)
                out.append(r(s))
            elif col == metadata.MEMBERSHIPS:
                m = self._memberships.get(track)
                if m is None:
                    out.append(tui_util.TextRight(""))
                else:
                    out.append(tui_util.TextRight(str(len(m))))
        return out

    def get_field_values_for_sorting(self, tracks: list[str], field: str) -> list[str]:
        index = metadata.TAG_NAME_TO_TAG_NO[field]
        if index == metadata.MEMBERSHIPS:
            return [len(self._memberships.get(t, [])) for t in tracks]
        out = []
        for t in tracks:
            record = self.get_metadata_for_track(t)

            out.append(metadata.RenderFieldForSort(record, index))
        return out


class MetadataScreen(textual.screen.ModalScreen):
    """Modal two-column (name, value) table of a file's metadata."""
    BINDINGS = [
        ("escape", "quit", "Close"),
        ("i", "quit", "Close"),
    ]

    DEFAULT_CSS = """
    MetadataScreen {
        align: center middle;

    }

    #meta {
        border: round $primary;
        width: 90%;
        height: 80%;
    }


    """

    def __init__(self, title: str, rows: list[tuple[str, typing.Any]], **kwargs):
        super().__init__(**kwargs)
        self._title = title
        self._rows = rows
        self._table = None

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical(id="meta"):
            self._table = textual.widgets.DataTable(
                cursor_type="cell", zebra_stripes=True)
            yield self._table
            yield textual.widgets.Label("", id="status")

    def on_mount(self) -> None:
        self.query_one("#meta").border_title = self._title
        self._table.add_column("Name", width=30)
        self._table.add_column("Value")
        for key, value in self._rows:
            if isinstance(value, list):
                self._table.add_row(str(key), str(value[0]))
                for v in value[1:]:
                    self._table.add_row("", str(v))
            else:
                self._table.add_row(str(key), str(value))
        self._table.focus()

    def on_data_table_cell_selected(self, event: textual.widgets.DataTable.CellSelected) -> None:
        cell_text = str(event.value)
        status_label = self.query_one("#status", textual.widgets.Label)
        status_label.update(f"Copied: {cell_text}")

    def action_quit(self) -> None:
        self.dismiss()


class CoverArtScreen(textual.screen.ModalScreen[None]):
    """Display embedded and directory artwork side by side."""

    BINDINGS = [("escape", "close", "Close")]

    DEFAULT_CSS = """
    CoverArtScreen { align: center middle; }
    CoverArtScreen > Horizontal {
        width: 90%;
        height: 90%;
        border: round $primary;
    }
    CoverArtScreen Vertical { width: 1fr; height: 1fr; }
    CoverArtScreen Image {
        width: auto;
        height: auto;
        max-width: 100%;
        max-height: 100%;
    }
    """

    def __init__(self, embedded: PIL.Image.Image | None,
                 directory: PIL.Image.Image | None) -> None:
        super().__init__()
        self._embedded = embedded
        self._directory = directory

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Horizontal():
            for title, image in (("Embedded", self._embedded),
                                 ("Directory", self._directory)):
                with textual.containers.Vertical():
                    yield textual.widgets.Label(title)
                    if image is None:
                        yield textual.widgets.Label("No artwork found")
                    else:
                        yield textual_image.widget.Image(image)

    def action_close(self) -> None:
        self.dismiss()


class TrackBrowser(textual.widget.Widget):
    """A Textual widget for browsing songs from a TrackDB"""
    DEFAULT_CSS = CSS

    BINDINGS = [
        ("s", "sort", "Sort Rows"),
        ("f", "filter", "Filter Rows"),
        ("e", "edit_metadata_track", "Edit Metadata"),
        ("control+e", "edit_metadata_marked_tracks", "Edit Marked Metadata"),

        ("b", "measure_bpm", "Measure BPM"),
        ("I", "show_info", "Info"),
        ("S", "show_spectrogram", "Show Spectrogram"),
        ("A", "show_cover_art", "Show Cover Art"),
        ("w", "toggle_writable", "Toggle Read/Write"),

        tui_util.NoShow("W", "force_writable", "Force Writable"),

        ("m", "list_membership", "List Membership"),
        tui_util.NoShow("l", "edit_column_layout", "Edit Column Layout"),
        #
        tui_util.NoShow("space", "toggle_selected", "(Un)Select Row"),
        tui_util.NoShow("j", "junk_track", "Junk Current Tracks"),
        tui_util.NoShow("control+j", "junk_marked_track",
                        "Junk Marked Tracks"),
        tui_util.NoShow("c", "copy_row", "Copy Row"),
        tui_util.NoShow("ctrl+c", "copy_marked_rows", "Copy Marked Rows"),
        tui_util.NoShow("x", "cut_row", "Cut Marked Rows"),
        tui_util.NoShow("ctrl+x", "cut_marked_rows", "Cut Marked Rows"),
        tui_util.NoShow("ctrl+v", "paste_rows", "Paste Rows"),
        tui_util.NoShow("ctrl+a", "mark_unmark_all", "(Un)mark All"),
        tui_util.NoShow("shift+up", "move_row_up", "Move Row Up"),
        tui_util.NoShow("shift+down", "move_row_down", "Move Row Down"),
        #
        tui_util.NoShow("shift+left", "resize_column_left",
                        "Resize Column Left"),
        tui_util.NoShow("shift+right", "resize_column_right",
                        "Resize Column Right"),
        tui_util.NoShow("shift+end", "move_column_right",
                        "Move Column To Right End"),
        tui_util.NoShow("shift+home", "move_column_left",
                        "Move Column To Left End"),
    ]

    def __init__(
        self,
        data_provider: DataProvider,
        active_playlist: ActivePlaylist | None,
        layout: layout.Layout,
        clipboard: tui_util.Clipboard,
        query_db: input_widget.QueryDB,
        **kwargs
    ):
        """
        Initialize the TrackBrowser widget.

        Args:
            data_provider: An instance of DataProvider providing track data
            layout: Layout defining the metadata fields and widths to display
            query_db: Query history for the input
            **kwargs: Additional arguments passed to the parent Widget
        """
        super().__init__(**kwargs)
        #
        self._data_provider = data_provider
        self._current_epoch = None
        self._active_playlist = active_playlist
        self._clipboard = clipboard
        #
        self._tracks: list[str] = []
        self._flags: list[int] = []
        self._row_keys: list[str] = []
        #
        self._table = textual.widgets.DataTable(
            zebra_stripes=True, cursor_type="row", id="track_table")
        self._query_input = input_widget.InputWithHistory(
            query_db, placeholder="Enter filter expression", id="query-input")
        self._query_mode = textual.widgets.Select(
            [("Filter", "filter"), ("Mark", "mark"), ("Unmark", "unmark")],
            value="mark" if self._active_playlist else "filter",
            allow_blank=False, id="query-mode")
        self._header = textual.widgets.Label("", id="header")
        self._status = textual.widgets.Label("", id="status")
        #
        self._header_selection = tui_util.HeaderSelection(
            layout, self.set_status)
        self._sort_ascending: bool = True
        #
        self._rows_have_changed = False
        self._populate_table_with_columns()
        #
        if self._active_playlist:
            self._tracks = self._active_playlist.get_original_tracks()
        else:
            self._tracks = self._data_provider.all_tracks()

    def compose(self) -> textual.app.ComposeResult:
        """Yield the query controls and child DataTable that renders the browser rows."""
        #
        # DataTable need to be wrapped into  Vertical container
        # to avoid a bug in Textual where the table will use too much vertical space
        with textual.containers.Vertical(id="table-container"):
            yield self._table
        yield self._header
        with textual.containers.Horizontal(id="query-bar"):
            yield self._query_input
            yield self._query_mode
        yield self._status

    def change_layout(self, layout: layout.Layout) -> None:
        self._header_selection = tui_util.HeaderSelection(
            layout, self.set_status)
        self._table.clear(columns=True)
        self._populate_table_with_columns()
        self._delete_and_recreate_all_rows()

    def set_status(self, message: str) -> None:
        self._status.update(message)

    def _delete_and_recreate_all_rows(self) -> None:
        """Note, this is expensive as it deletes and recreates all rows in the table."""
        table = self._table
        current_row = max(0, min(table.cursor_row, len(self._tracks) - 1))
        scroll_offset = table.scroll_offset
        table.clear()
        ids = self._header_selection.get_col_ids()
        start = time.perf_counter()
        rows = []
        for t, is_selected in zip(self._tracks, self._flags):
            rows.append([
                _FLAGS_TO_STRING[is_selected],
                *self._data_provider.get_row_cells(t, ids)])
        logging.info("Time for row generation: %.6f seconds",
                     time.perf_counter() - start)
        start = time.perf_counter()

        table.loading = True
        for r in rows:
            self._row_keys.append(table.add_row(*r))
        table.loading = False

        logging.info("Time for adding to %d rows to table: %.6f seconds",
                     len(self._row_keys), time.perf_counter() - start)

        start = time.perf_counter()
        # table._update_dimensions(self._row_keys)
        logging.info("Time for updating dimensions: %.6f seconds",
                     time.perf_counter() - start)

        start = time.perf_counter()
        if self._tracks:
            table.move_cursor(row=current_row, animate=False)
            # Restore the scroll offset once the rebuilt table has been laid out.
            table.scroll_to(y=scroll_offset.y, animate=False)
        self._update_header()
        logging.info("Time for updating cursor and header: %.6f seconds",
                     time.perf_counter() - start)

    def _render_stats_for_track(self, tracks: list[str], verbose: bool) -> str:
        num = len(tracks)
        duration, size = self._data_provider.get_total_duration_and_size(
            tracks)
        dur_str = metadata.RenderDurationForDisplay(duration)
        size_str = metadata.RenderSizeForDisplay(size)
        if verbose:
            return f"[b]#tracks:[/b] {num}  [b]duration:[/b] {dur_str}   [b]size:[/b] {size_str}MB"
        return f"  (marked: {num}  {dur_str}  {size_str}MB)"

    def _get_state(self) -> str:
        if not self._active_playlist:
            return "  "
        elif not self._active_playlist.is_writable():
            return "🔒"
        elif self._rows_have_changed:
            return "⚠️"
        else:
            return "  "

    def _update_header(self) -> None:
        stats = self._render_stats_for_track(self._tracks, verbose=True)
        marked_tracks = [t for t, f in zip(
            self._tracks, self._flags) if f & FLAG_MARKED]
        marked_stats = ""
        if marked_tracks:
            pass
        marked_stats = self._render_stats_for_track(
            marked_tracks, verbose=False)
        state = self._get_state()
        pl = self._active_playlist.playlist if self._active_playlist else "ALL TRACKS"
        m = f"{state} [b]{pl}[/b]: {stats} {marked_stats}"
        logging.info("Updating header: %s", m)
        self._header.update(m)

    def _populate_table_with_columns(self):
        table = self._table
        table.add_column(tui_util.FIRST_COLUMN_KEY, width=2,
                         key=tui_util.FIRST_COLUMN_KEY)
        for title, tag, width in self._header_selection.get_column_titles_and_widths():
            table.add_column(title, width=width, key=tag)

    def _install_tracks(self, tracks: list[str]) -> None:
        """Refresh the data provider and update the table."""
        logging.info("Installing %d tracks", len(tracks))
        playing, _, _ = self.get_row(self.get_playing_index())
        self._tracks = tracks
        self._flags = [0] * len(self._tracks)
        self._row_keys = []
        for i, track in enumerate(self._tracks):
            if track == playing:
                self._flags[i] |= FLAG_PLAYING
                break
        self._delete_and_recreate_all_rows()

    def _update_one_row(self, track, flags, row_key) -> None:
        table = self._table
        ids = self._header_selection.get_col_ids()
        row = [_FLAGS_TO_STRING[flags]] + \
            self._data_provider.get_row_cells(track, ids)

        table._data[row_key] = {
            column.key: cell
            for column, cell in zip_longest(table.ordered_columns, row)
        }
        table._update_count += 1
        table.refresh()

    # ======================================================================

    def get_current_index(self) -> int | None:
        """Get the index, filename, and row key of the currently selected row"""
        row_index = self._table.cursor_row
        if 0 <= row_index < len(self._tracks):
            return row_index
        return None

    def get_playing_index(self) -> int | None:
        """Get the filename of the currently selected row"""
        for i, flags in enumerate(self._flags):
            if flags & 2:
                return i
        return None

    def get_row(self, index) -> tuple[str | None, int | None, str | None]:
        if index is None or not (0 <= index < len(self._tracks)):
            return None, None, None
        return self._tracks[index], self._flags[index], self._row_keys[index]

    def set_playing_index(self, index):
        for i, flag in enumerate(self._flags):
            if i == index:
                new_flag = flag | FLAG_PLAYING
            else:
                new_flag = flag & ~FLAG_PLAYING
            if flag != new_flag:
                self._table.update_cell_at((i, 0), _FLAGS_TO_STRING[new_flag])
                self._flags[i] = new_flag
    # ======================================================================

    def refresh_table(self) -> None:
        """plays the role of on_mount"""
        logging.info("TrackBrowser::refresh_table  %d tracks",
                     len(self._tracks))

        if len(self._tracks) != len(self._flags):
            self._current_epoch = self._data_provider.get_epoch()
            # only happens at mount time
            tracks = self._tracks
            self._install_tracks(tracks)
            if self._active_playlist:
                self._mark_tracks(self._active_playlist.pre_marked_tracks)
            return
        old_epoch = self._current_epoch
        self._current_epoch = self._data_provider.get_epoch()
        if self._current_epoch != old_epoch:
            for track, flags, row_key in zip(self._tracks, self._flags, self._row_keys):
                self._update_one_row(track, flags, row_key)

    def on_data_table_header_selected(self, event: textual.widgets.DataTable.HeaderSelected) -> None:
        self._header_selection.header_selection(event)
        self._sort_ascending = True

    # triggers when enter is pressed inside query input widget_
    def on_input_submitted(self, event: textual.widgets.Input.Submitted) -> None:
        self.action_filter()

    # ======================================================================

    def _force_new_table_row_order(self) -> None:
        row_locations = type(self._table._row_locations)({})
        for i, row_key in enumerate(self._row_keys):
            row_locations[row_key] = i
        self._table._row_locations = row_locations
        self._table._update_count += 1
        self._table.refresh()

    def _set_new_row_sequence(self, tracks, flags, row_keys, row_key_del) -> None:
        if USE_FAST_UPDATE_HACK:
            for r in row_key_del:
                self._remove_row(r)
            self._tracks = tracks
            self._flags = flags
            self._row_keys = row_keys
            self._force_new_table_row_order()
            self._update_header()
        else:
            self._tracks = tracks
            self._flags = flags
            self._delete_and_recreate_all_rows()

    def _sort_generic(self, reverse: bool):
        field = self._header_selection.get_active_col_key()
        if not field:
            self.set_status("No column selected")
            return
        if field == tui_util.FIRST_COLUMN_KEY:
            values = self._flags[:]
        else:
            values = self._data_provider.get_field_values_for_sorting(
                self._tracks, field)
        logging.info("Sorting tracks by field: %s, reverse: %s, number of values: %s",
                     field, reverse, len(values))
        combo = list(zip(values,
                         self._tracks,
                         self._flags,
                         # force a sorting decision as we cannot compare row_keys
                         range(len(self._row_keys)),
                         self._row_keys))
        sorted_combo = sorted(combo, reverse=reverse)
        _, sorted_tracks, sorted_flags, _, sorted_row_keys = zip(*sorted_combo)
        sorted_tracks, sorted_flags, sorted_row_keys = list(
            sorted_tracks), list(sorted_flags), list(sorted_row_keys)

        assert len(self._tracks) == len(sorted_tracks)
        assert len(self._flags) == len(sorted_flags)
        self._set_new_row_sequence(
            sorted_tracks, sorted_flags, sorted_row_keys, set())

    def _remove_row(self, row_key):
        # Prevent the removed cells from triggering dimension updates
        self._table._updated_cells.clear()
        del self._table.rows[row_key]
        del self._table._data[row_key]

    def _maybe_mark_dirty(self) -> bool:
        if not self._active_playlist:
            return True
        if not self._active_playlist.is_writable():
            self.set_status("Playlist is read-only")
            return False
        self._rows_have_changed = True
        return True

    # ======================================================================

    def _get_not_selected_triples(self, use_current: bool):
        tracks, flags, row_keys, row_keys_del = [], [], [], set([])

        if use_current:
            index = self.get_current_index()
            assert index is not None
            row_keys_del.add(self._row_keys[index])
        else:
            for f, r in zip(self._flags, self._row_keys):
                if f & FLAG_MARKED:
                    row_keys_del.add(r)
        for t, f, r in zip(self._tracks, self._flags, self._row_keys):
            if r not in row_keys_del:
                tracks.append(t)
                flags.append(f)
                row_keys.append(r)
        return tracks, flags, row_keys, row_keys_del

    def _cut_copy_shared(self, use_current: bool) -> int:
        selected = self._get_current_or_marked_tracks(use_current)
        if not selected:
            self.set_status("No rows selected")
            return 0
        self._clipboard.set(tui_util.TRACK_ROWS_CLIPBOARD_TAG, selected)
        return len(selected)

    def action_copy_marked_rows(self) -> None:
        n = self._cut_copy_shared(False)
        if n:
            self.set_status(f"Copied {n} rows")

    def action_copy_row(self) -> None:
        n = self._cut_copy_shared(True)
        if n:
            self.set_status(f"Copied {n} rows")

    def _cut_rows_generic(self, use_current: bool) -> None:
        if not self._maybe_mark_dirty():
            return
        n = self._cut_copy_shared(use_current)
        if n == 0:
            return

        tracks, flags, row_keys, row_keys_del = self._get_not_selected_triples(
            use_current)
        self._set_new_row_sequence(tracks, flags, row_keys, row_keys_del)
        self.set_status(f"Cut {n} rows")

    def action_cut_marked_rows(self) -> None:
        self._cut_rows_generic(False)

    def action_cut_row(self) -> None:
        self._cut_rows_generic(True)

    def action_paste_rows(self) -> None:
        if not self._maybe_mark_dirty():
            return
        new_tracks = self._clipboard.get(tui_util.TRACK_ROWS_CLIPBOARD_TAG)
        if not new_tracks:
            self.set_status("Row clipboard is empty")
            return

        row = self.get_current_index()
        index = row + 1 if row is not None else len(self._tracks)
        tracks = self._tracks[:index] + new_tracks + self._tracks[index:]
        flags = self._flags[:index] + \
            ([1] * len(new_tracks)) + self._flags[index:]
        # we need to create the new rows in USE_FAST_UPDATE_HACK mode before we can reorder them
        if USE_FAST_UPDATE_HACK:
            new_row_keys = []
            ids = self._header_selection.get_col_ids()
            for t in new_tracks:
                flag_str = _FLAGS_TO_STRING[1]
                rest_row = self._data_provider.get_row_cells(t, ids)
                row_key = self._table.add_row(flag_str, *rest_row)
                new_row_keys.append(row_key)
            row_keys = self._row_keys[:index] + \
                new_row_keys + self._row_keys[index:]
        else:
            row_keys = []

        self._set_new_row_sequence(tracks, flags, row_keys, set())
        self.set_status(f"Pasted {len(new_tracks)} rows")

    def action_sort(self):
        """Sort filenames in ascending order and refresh the table"""
        logging.info(f"Sorting tracks, ascending: {self._sort_ascending}")
        if self._sort_ascending:
            self._sort_generic(reverse=False)
        else:
            self._sort_generic(reverse=True)
        self._sort_ascending = not self._sort_ascending

    def action_move_row_up(self) -> None:

        current_row = self.get_current_index()
        if current_row is None or current_row == 0:
            return
        if not self._maybe_mark_dirty():
            return
        t = self._tracks
        t[current_row - 1], t[current_row] = t[current_row], t[current_row - 1]
        f = self._flags
        f[current_row - 1], f[current_row] = f[current_row], f[current_row - 1]
        r = self._row_keys
        r[current_row - 1], r[current_row] = r[current_row], r[current_row - 1]
        self._set_new_row_sequence(t, f, r, set())
        self._table.action_cursor_up()

    def action_move_row_down(self) -> None:

        current_row = self.get_current_index()
        if current_row is None or current_row == len(self._tracks) - 1:
            return
        if not self._maybe_mark_dirty():
            return
        t = self._tracks
        t[current_row + 1], t[current_row] = t[current_row], t[current_row + 1]
        f = self._flags
        f[current_row + 1], f[current_row] = f[current_row], f[current_row + 1]
        r = self._row_keys
        r[current_row + 1], r[current_row] = r[current_row], r[current_row + 1]
        self._set_new_row_sequence(t, f, r, set())
        self._table.action_cursor_down()

    def action_move_column_right(self) -> None:
        self._header_selection.move_column_right(self._table)

    def action_move_column_left(self) -> None:
        self._header_selection.move_column_left(self._table)

    def action_edit_column_layout(self) -> None:
        self.set_status("Editing column layout")
        self.post_message(EditColumnLayout(
            self._header_selection.get_current_layout().name))

    # ======================================================================

    def action_resize_column_left(self) -> None:
        self._header_selection.resize_column(self._table, -1)

    def action_resize_column_right(self) -> None:
        self._header_selection.resize_column(self._table, 1)

    def action_show_info(self) -> None:
        """Show the metadata of the file under the cursor."""
        filename, _, _ = self.get_row(self.get_current_index())
        if filename is None:
            self.set_status("No row under cursor")
            return

        rows = metadata_dumper.ExtractMetadataRaw(filename)
        self.app.push_screen(MetadataScreen(filename, rows))

    def action_show_spectrogram(self) -> None:
        filename, _, _ = self.get_row(self.get_current_index())
        if filename is None:
            self.set_status("No row under cursor")
            return
        values = media_player.ExtractSpectrumValues(filename, 1000, 256)
        image = audio_analysis.ImageFromSpectrumValues(values)
        self.app.push_screen(tui_util.ImageScreen(image))

    def action_show_cover_art(self) -> None:
        filename, _, _ = self.get_row(self.get_current_index())
        if filename is None:
            self.set_status("No row under cursor")
            return
        embedded = metadata_cache.LoadCoverArtEmbedded(filename)
        directory = metadata_cache.LoadCoverArtDirectory(filename)
        self.app.push_screen(CoverArtScreen(embedded, directory))


    def action_list_membership(self) -> None:
        """Show the playlists containing the track under the cursor."""
        index = self.get_current_index()
        if index is None:
            self.set_status("No row under cursor")
            return
        filename, _, _ = self.get_row(index)
        if filename is None:
            self.set_status("No row under cursor")
            return
        playlists = self._data_provider.get_memberships_for_track(filename)
        self.app.push_screen(
            membership_widget.MembershipScreen(filename, playlists))

    def _generic_edit_metadata(self, tracks: set[str]) -> None:
        assert tracks
        try:
            editor = editor_widget.MetadataEditor(tracks)
        except (OSError, ValueError, KeyError, TypeError, mutagen.MutagenError) as error:
            self.set_status(f"Cannot load metadata: {error}")
            return

        def _screen_closed(changed: bool | None) -> None:
            logging.info(
                "Metadata editor closed: metadata changed=%s", bool(changed))
            if changed:
                self._data_provider.refresh_tracks(list(tracks))
                for track, flags, row_key in zip(self._tracks, self._flags, self._row_keys):
                    if track not in tracks:
                        continue
                    self._update_one_row(track, flags, row_key)
        self.app.push_screen(editor, _screen_closed)

    def action_edit_metadata_track(self) -> None:
        index = self.get_current_index()
        if index is None:
            self.set_status("No files to edit")
            return
        filename, _, _ = self.get_row(index)
        self._generic_edit_metadata(set([filename]))

    def action_edit_metadata_marked_tracks(self) -> None:
        filenames = set(self._tracks[i]
                        for i, flags in enumerate(self._flags) if flags & FLAG_MARKED)

        if not filenames:
            self.set_status("No marked tracks to edit")
            return
        self._generic_edit_metadata(filenames)

    def _remove_deleted_tracks(self, tracks: set[str]) -> None:
        if not tracks:
            return
        self._data_provider.forget_tracks(tracks)
        remaining = [(track, flags) for track, flags in zip(self._tracks, self._flags)
                     if track not in tracks]
        self._tracks = [track for track, _ in remaining]
        self._flags = [flags for _, flags in remaining]
        self._row_keys = []
        self._delete_and_recreate_all_rows()

    def _get_current_or_marked_tracks(self, use_current: bool) -> list[str]:
        if use_current:
            index = self.get_current_index()
            if index is None:
                return []
            return [self._tracks[index]]
        return [t for t, f in zip(self._tracks, self._flags) if f & FLAG_MARKED]

    def _generic_junk_tracks(self, use_current: bool) -> None:
        junk_tracks = set(self._get_current_or_marked_tracks(use_current))
        if not junk_tracks:
            return

        if self._active_playlist is not None:
            self.set_status(
                "Purging tracks is only possible in all tracks view")
            return

        def _confirm(confirmed: bool | None) -> None:
            if not confirmed:
                return
            try:
                self._data_provider.delete_tracks(list(junk_tracks))
            except (client.ClientError, OSError) as error:
                logging.exception("Cannot delete track")
                self.set_status(f"Cannot delete track: {error}")
                return
            tracks, flags, row_keys = [], [], []
            row_keys_del = []
            for t, f, r in zip(self._tracks, self._flags, self._row_keys):
                if t not in junk_tracks:
                    tracks.append(t)
                    flags.append(f)
                    row_keys.append(r)
                else:
                    row_keys_del.append(r)
            self._set_new_row_sequence(
                self._tracks, self._flags, self._row_keys, set(row_keys_del))
            self.set_status(f"Trashed {len(tracks)}")

        m = str(junk_tracks) if len(
            junk_tracks) == 1 else f"{len(junk_tracks)} tracks"
        self.app.push_screen(
            tui_util.ConfirmScreen(f"Trash {m}?"), _confirm)

    def action_junk_track(self) -> None:
        self._generic_junk_tracks(True)

    def action_junk_marked_tracks(self) -> None:
        self._generic_junk_tracks(False)

    def action_measure_bpm(self) -> None:
        filename, flags, row_key = self.get_row(self.get_current_index())
        if filename is None:
            self.set_status("No row under cursor")
            return
        try:
            screen = bpm_widget.BpmScreen(filename)
        except (OSError, ValueError, KeyError, TypeError, mutagen.MutagenError) as error:
            logging.exception("Cannot load metadata for %s", filename)
            self.set_status(f"Cannot load metadata: {error}")
            return

        def _screen_closed(changed: bool | None) -> None:
            logging.info("BPM screen closed: BPM changed=%s", bool(changed))
            if changed:
                self._data_provider.refresh_tracks([filename])
                self._update_one_row(filename, flags, row_key)

        self.app.push_screen(screen, _screen_closed)

    def action_toggle_selected(self) -> None:
        """Toggle the selected bit for the current table row."""

        row = self._table.cursor_row
        filename = self._tracks[row]
        self._flags[row] ^= FLAG_MARKED
        flags = self._flags[row]
        self._table.update_cell_at((row, 0), _FLAGS_TO_STRING[flags])
        self._update_header()
        self.set_status(
            f"Flag change: {flags}: {filename}")

    def action_mark_unmark_all(self):
        all_set = all(flags & 1 for flags in self._flags)
        for i, old_flag in enumerate(self._flags):
            if all_set:
                new_flag = old_flag & ~FLAG_MARKED
            else:
                new_flag = old_flag | FLAG_MARKED
            if new_flag != old_flag:
                self._flags[i] = new_flag
                self._table.update_cell_at(
                    (i, 0), _FLAGS_TO_STRING[self._flags[i]])
        self._update_header()
        self.set_status(
            "Unselected all rows" if all_set else "Selected all rows")

    def _mark_tracks(self, tracks_list: set[str]) -> int:
        tracks_set = set(tracks_list)
        count = 0
        for i, filename in enumerate(self._tracks):
            if filename in tracks_set and not self._flags[i] & FLAG_MARKED:
                self._flags[i] |= FLAG_MARKED
                self._table.update_cell_at(
                    (i, 0), _FLAGS_TO_STRING[self._flags[i]])
                count += 1
        return count

    def _unmark_tracks(self, tracks_list: set[str]) -> int:
        tracks_set = set(tracks_list)
        count = 0
        for i, filename in enumerate(self._tracks):
            if filename in tracks_set and self._flags[i] & FLAG_MARKED:
                self._flags[i] &= ~FLAG_MARKED
                self._table.update_cell_at(
                    (i, 0), _FLAGS_TO_STRING[self._flags[i]])
                count += 1
        return count

    def action_filter(self):
        """Filter the tracks based on the query input"""
        query = self._query_input.get_input()
        mode = self._query_mode.value
        if self._active_playlist:
            tracks = self._tracks
        else:
            tracks = self._data_provider.all_tracks()
        if query:
            logging.info("Filtering %d tracks with query: %s",
                         len(tracks), query)
            try:
                start = time.perf_counter()

                def track__iterator():
                    gm = self._data_provider.get_metadata_for_track
                    for t in tracks:
                        yield gm(t)

                tracks = query_metainfo.QueryTracks(query, track__iterator())
                elapsed = time.perf_counter() - start
                self._query_input.record_good_query(query)
            except Exception as ex:
                logging.exception("Error while filtering tracks")
                self.set_status(f"Query Error: {str(ex)}")
                return

        if mode == "mark":
            n = self._mark_tracks(set(tracks))
            self._update_header()
            self.set_status(f"Marked {n} tracks")
        elif mode == "unmark":
            n = self._unmark_tracks(set(tracks))
            self._update_header()
            self.set_status(f"Unmarked {n} tracks")
        elif mode == "filter":
            self._install_tracks(tracks)
            self.set_status(f"Filtered {len(tracks)} tracks")
        else:
            self.set_status(f"Unknown query mode: {mode}")

    def action_toggle_writable(self) -> None:
        """Toggle between writable and readonly mode."""
        if not self._active_playlist:
            return
        if not self._active_playlist.is_writable():
            if self._active_playlist.make_writable(False):
                self.set_status("Playlist unlocked")
                self._update_header()
            else:
                self.set_status("Failed to unlock playlist")
            return

        if not self._rows_have_changed:
            if self._active_playlist.cancel_writable():
                self.set_status("Playlist locked")
                self._update_header()
            else:
                self.set_status("Failed to lock playlist")
            return

        def _handle_confirm(res):
            if res:
                self._active_playlist.update_playlist(self._tracks)
            else:
                self._install_tracks(
                    self._active_playlist.get_original_tracks())
            self._active_playlist.cancel_writable()
            self._rows_have_changed = False
            self._update_header()

        self.app.push_screen(tui_util.ConfirmScreen("Save playlist changes?"),
                             _handle_confirm)

    # called by subclass
    def clean_exit_check(self):
        if not self._active_playlist:
            return
        logging.info("Performing clean exit check dirty: %s",
                     self._rows_have_changed)
        if self._active_playlist.is_writable():
            if self._rows_have_changed:
                def _handle_confirm(res):
                    if res:
                        self._active_playlist.update_playlist(self._tracks)
                    self._active_playlist.cancel_writable()
                self.app.push_screen(tui_util.ConfirmScreen("Save playlist changes?"),
                                     _handle_confirm)

            else:
                self._data_provider.cancel_writable()

    def action_force_writable(self) -> None:
        """Steal the lock for the playlist."""
        if not self._active_playlist.is_writable():
            if self._active_playlist.make_writable(True):
                self.set_status("Playlist lock stolen")
                self._update_header()
            else:
                self.set_status("Failed to steal playlist lock")


_FIELD_TO_CELL_RENDERER = {
    metadata.DURATION:
        lambda s: tui_util.TextRight(metadata.RenderDurationForDisplay(
            metadata.StrToTimedelta(s))),
    metadata.FILE_SIZE:
        lambda s: tui_util.TextRight(metadata.RenderSizeForDisplay(s)),
    #
    metadata.PUBLISH_DATE:
        lambda s: tui_util.TextRight(s),
    metadata.FILE_MODIFICATION_DATE:
        lambda s: tui_util.TextRight(s),
    #
    metadata.SAMPLE_RATE:
        lambda s: tui_util.TextRight(str(s)),
    metadata.SAMPLE_BITS:
        lambda s: tui_util.TextRight(str(s)),
    metadata.CHANNELS:
        lambda s: tui_util.TextRight(str(s)),
    metadata.TRACK:
        lambda s: tui_util.TextRight(str(s)),

    #
    metadata.ALBUM_GAIN:
        lambda s: tui_util.TextRight(f"{float(s):.1f}"),
    metadata.TRACK_GAIN:
        lambda s: tui_util.TextRight(f"{float(s):.1f}"),
    metadata.ALBUM_PEAK:
        lambda s: tui_util.TextRight(f"{float(s):.1f}"),
    metadata.TRACK_PEAK:
        lambda s: tui_util.TextRight(f"{float(s):.1f}"),
    #
    metadata.BPM:
        lambda s: tui_util.TextRight(f"{float(s):.1f}"),
    #
}


def _DefaultRenderer(s: str):
    return tui_util.TextLeft(s.replace(metadata.RS, " · "))


if __name__ == "__main__":
    import logger_widget
    import argparse

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")
    args = parser.parse_args()

    gServer = client.connect(args.host)

    # Create and run the app

    class _TrackBrowserScreen(textual.screen.Screen):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self._track_browser: TrackBrowser | None = None

        def compose(self) -> textual.app.ComposeResult:
            self._track_browser = TrackBrowser(
                DataProvider(gServer), None, layout.DEFAULT_LAYOUT,
                tui_util.Clipboard(gServer), input_widget.QueryDB(gServer))
            yield self._track_browser
            yield textual.widgets.Footer()

        def on_mount(self) -> None:
            logging.info("TrackBrowserScreen mounted")
            self._track_browser.refresh_table()

    class _App(textual.app.App):
        SCREENS = {
            "logger": logger_widget.LoggerScreen,
        }

        def on_mount(self) -> None:
            self.push_screen("logger")
            self.pop_screen()

            self.push_screen(_TrackBrowserScreen())
            logging.info("app mounted")

        def on_ready(self) -> None:
            logging.info("app ready")

        BINDINGS = [
            ("f9", "show_logger", "Logger")
        ]

        def action_show_logger(self) -> None:
            if not isinstance(self.screen, logger_widget.LoggerScreen):
                self.push_screen("logger")

    loop = media_player.GstBackgroundLoop()
    try:
        app = _App()
        app.run()
    finally:
        loop.stop_loop()
