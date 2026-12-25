"""Layout editor widget for managing column layouts of track tables."""

import logging

#
import textual
import textual.widget
import textual.screen
import textual.widgets
import textual.app
import textual.containers

#
import layout
import tui_util


class LayoutChanged(textual.message.Message):
    def __init__(self, name: str) -> None:
        self.layout_name = name
        super().__init__()


class NewLayoutSelected(textual.message.Message):
    def __init__(self, name: str) -> None:
        self.layout_name = name
        super().__init__()



FLAG_MARKED = 1 << 0


_FLAGS_TO_STRING: list[str] = [
    tui_util.TextLeft(""),
    tui_util.TextLeft("■"),
]


class LayoutEditorScreen(textual.screen.Screen):
    """A Textual widget for editing the layout of a track table"""
    DEFAULT_CSS = """
    LayoutEditorScreen {
        align: center middle;
    }

    LayoutEditorScreen > Vertical {
        border: round $primary;
        width: 80%;
        height: 80%;
    }


    #left {
        padding-right: 1;
    }


    LayoutEditor {
        padding-top: 1;
        layout: vertical;
        height: 1fr;
    }

    LayoutEditor #name-bar {
        height: 1;
    }

    LayoutEditor #name {
        height: 1;
    }
"""

    HELP = """# help message for Layout Editor

## Navigation

    Use the 'tab' key to navigate through the 3 components of the layout editor.
    1. Layout Browser (left panel)
    2. Name Input (top right panel)
    3. Table Editor (bottom right panel)

## Layout Browser

  Use  'up' and 'down' keys to navigate through the layout browser.
  Press 'enter' to select a layout.
  Pressing 'd' will duplicate the current layout which is the only way to create a new layout.
  Pressing'esc' will exit the layout browser without selecting a new layout.
  Press 'ctrl+s' to save changes to the layout (if it has been modified).
  Press 'ctrl+r' to revert changes to the layout.

## Name Input

    Here you can edit the name of the currently selected layout.
    This is especially useful when you want to rename a duplicated layout.
    Press 'enter' to submit the new name.

## Table Editor

    Here you can edit the layout of the track table.
    Use the cursor keys to navigate through the table editor.
    You can toggle the visibility of columns with 'space'.
    'shift-up' and 'shift-down' will reorder columns.
    'shift-left' and 'shift-right' will change the width of columns.

"""
    BINDINGS = [
        tui_util.NoShow("r", "refresh", "Refresh"),
        ("ctrl+s", "save", "Save Layout"),
        ("ctrl+r", "revert", "Revert Layout"),
        ("d", "clone", "Duplicate Layout"),
        ("escape", "quit", "Back"),
    ]

    def __init__(self, corpus: LayoutCorpus, current_layout_name, **kwargs):
        """
        Initialize the LayoutEditor widget.

        Args:
            **kwargs: Additional arguments passed to the parent Widget.
        """
        super().__init__(**kwargs)
        #
        self._corpus = corpus
        self._original_layout_name = current_layout_name
        self._current_layout = corpus.get(current_layout_name)

        #
        self._table_editor = LayoutEditor(self._current_layout)
        #
        self._table_browser = LayoutBrowser(corpus, current_layout_name)
        #
        self._status = textual.widgets.Label("Hello World!!!")
        self._name_input = textual.widgets.Input(id="name-input")

    def compose(self) -> textual.app.ComposeResult:
        """Yield the query controls and child DataTable that renders the browser rows."""
        with textual.containers.Vertical():
            with textual.containers.Horizontal():
                with textual.containers.Vertical(id="left"):
                    yield self._table_browser
                with textual.containers.Vertical(id="right"):
                    yield self._name_input
                    # DataTable need to be wrapped into  Vertical container
                    # to avoid a bug in Textual where the table will use too much vertical space
                    # with textual.containers.Vertical(id="table-container"):
                    yield self._table_editor


            yield self._status
            yield textual.widgets.Footer()

    def _set_current_layout(self, layout: layout.Layout) -> None:
        self._current_layout = layout
        self._name_input.value = layout.name
        self._table_editor.set_layout(layout)

    def on_mount(self) -> None:
        self._set_current_layout(self._current_layout)

    def on_input_submitted(self, event: textual.widgets.Input.Submitted) -> None:
        if event.input is not self._name_input:
            return
        old_name = self._current_layout.name
        new_name = event.input.value.strip()
        if old_name == new_name:
            return
        try:
            self._corpus.rename(old_name, new_name)
        except KeyError as e:
            self.set_status(str(e))
            return
        self._table_browser.reload(new_name)
        self.set_status(f"Layout renamed {old_name} -> {new_name}.")

    def action_save(self) -> None:
        name = self._current_layout.name
        self._corpus.commit(name)
        self._table_browser.update_row(name)
        self.set_status(f"Saving {name}")

    def action_quit(self) -> None:
        if self._original_layout_name in self._corpus.layouts:
            self.dismiss(self._original_layout_name)
        else:
            default = self._corpus.default_layout()
            if default is None:
                raise RuntimeError("Cannot return a layout: the layout corpus is empty.")
            self.dismiss(default.name)

    def action_revert(self) -> None:
        name = self._current_layout.name
        self._set_current_layout(self._corpus.revert(name))
        self._table_browser.update_row(name)
        self.set_status(f"Reverted. {name}")

    def action_clone(self) -> None:
        try:
            cloned = self._corpus.clone(self._current_layout.name)
        except KeyError as e:
            self.set_status(str(e))
            return
        self._set_current_layout(cloned)
        self._table_browser.reload(cloned.name)
        self.set_status("Cloned - change name and save")

    def set_status(self, message: str) -> None:
        self._status.update(message)

    def on_layout_changed(self, message: LayoutChanged) -> None:
        self._table_browser.update_row(message.layout_name)
        self.set_status(f"Layout changed: {message.layout_name}")

    def on_new_layout_selected(self, message: NewLayoutSelected) -> None:
        self._set_current_layout(self._corpus.get(message.layout_name))
        self.set_status(f"Layout changed: {message.layout_name}")

    def on_data_table_row_selected(self, event: textual.widgets.DataTable.RowSelected) -> None:
        if event.data_table is self._table_browser._table:
            self.dismiss(self._current_layout.name)

    # ======================================================================


class LayoutEditor(textual.widget.Widget):
    BINDINGS = [
        tui_util.NoShow("space", "toggle_selected", "(Un)Select Row"),
        tui_util.NoShow("shift+up", "move_row_up", "Move Row Up"),
        tui_util.NoShow("shift+down", "move_row_down", "Move Row Down"),
        #
        tui_util.NoShow("shift+left", "dec_width", "Resize Column Left"),
        tui_util.NoShow("shift+right", "inc_width", "Resize Column Right"),
    ]

    DEFAULT_CSS = """
    #table {
        height: 1fr;
    }
"""

    def __init__(self: "LayoutEditor", layout, **kwargs):
        super().__init__(**kwargs)
        self._layout = None
        self._flags: list[bool] = []
        self._titles: list[str] = []
        self._widths: list[int] = []
        self._row_keys: list[str] = []
        self._table = self._make_table()
        self.set_layout(layout)

    def compose(self) -> textual.app.ComposeResult:
        yield self._table

    def _make_table(self) -> textual.widgets.DataTable:
        """Create a DataTable for displaying tracks"""
        dt: textual.widgets.DataTable = textual.widgets.DataTable(
            zebra_stripes=True, cursor_type="row", id="table")
        dt.fixed_columns = 0
        dt.add_column("Vis.", width=4)
        dt.add_column("Width", width=5)
        dt.add_column("Title", width=30)
        return dt

    def _delete_and_recreate_all_rows(self) -> None:
        """Note, this is expensive as it deletes and recreates all rows in the table."""
        table = self._table
        current_row = max(0, min(table.cursor_row, len(self._titles) - 1))
        scroll_offset = table.scroll_offset
        table.clear()
        rows = []
        for flag, width, title in zip(self._flags, self._widths, self._titles):
            rows.append([_FLAGS_TO_STRING[flag],
                         tui_util.TextRight(str(width)),
                         tui_util.TextLeft(title)
                         ])

        self._row_keys = table.add_rows(rows)
        table.move_cursor(row=current_row, animate=False)
        table.scroll_to(y=scroll_offset.y, animate=False)

    def set_layout(self, layout: layout.Layout) -> None:
        """Set the layout of the table based on the provided layout triples."""
        self._layout = layout
        self._titles, self._widths, self._flags = layout.get_triples()
        self._row_keys = []
        self._delete_and_recreate_all_rows()

    def _get_current_index(self) -> int | None:
        """Get the index, filename, and row key of the currently selected row"""
        if self._table is None or not self._table.has_focus:
            return None
        row_index = self._table.cursor_row
        if 0 <= row_index < len(self._titles):
            return row_index
        return None

    # ======================================================================
    def _signal_layout_changed(self) -> None:
        self._layout.update_from_triples(
            self._titles, self._widths, self._flags)
        self.post_message(LayoutChanged(self._layout.name))

    def action_move_row_up(self) -> None:

        index = self._get_current_index()
        if index is None or index == 0 or not self._flags[index]:
            return
        self._widths[index -
                     1], self._widths[index] = self._widths[index], self._widths[index - 1]
        self._titles[index -
                     1], self._titles[index] = self._titles[index], self._titles[index - 1]
        self._flags[index -
                    1], self._flags[index] = self._flags[index], self._flags[index - 1]
        self._row_keys[index -
                       1], self._row_keys[index] = self._row_keys[index], self._row_keys[index - 1]
        self._delete_and_recreate_all_rows()
        self._table.action_cursor_up()
        self._signal_layout_changed

    def action_move_row_down(self) -> None:

        index = self._get_current_index()
        if index is None or index == len(self._titles) - 1 or not self._flags[index+1]:
            return
        self._widths[index +
                     1], self._widths[index] = self._widths[index], self._widths[index + 1]
        self._titles[index +
                     1], self._titles[index] = self._titles[index], self._titles[index + 1]
        self._flags[index +
                    1], self._flags[index] = self._flags[index], self._flags[index + 1]
        self._row_keys[index +
                       1], self._row_keys[index] = self._row_keys[index], self._row_keys[index + 1]
        self._delete_and_recreate_all_rows()
        self._table.action_cursor_down()

        self._signal_layout_changed()

    def action_inc_width(self) -> None:
        i = self._get_current_index()
        if i is None:
            return
        self._widths[i] += 1
        self._signal_layout_changed()
        self._delete_and_recreate_all_rows()

    def action_dec_width(self) -> None:
        i = self._get_current_index()
        if i is None or self._widths[i] <= 1:
            return
        self._widths[i] -= 1
        self._signal_layout_changed()
        self._delete_and_recreate_all_rows()

    # ======================================================================
    def _move_row_to_position(self, index, position) -> None:
        self._widths.insert(position, self._widths.pop(index))
        self._titles.insert(position, self._titles.pop(index))
        self._flags.insert(position, self._flags.pop(index))
        self._row_keys.insert(position, self._row_keys.pop(index))
        self._delete_and_recreate_all_rows()

    def action_toggle_selected(self) -> None:
        """Toggle the selected bit for the current table row."""

        row = self._get_current_index()
        if row is None:
            return
        num_marked = sum(1 for f in self._flags if f & FLAG_MARKED)
        was_marked = self._flags[row] & FLAG_MARKED
        self._flags[row] ^= FLAG_MARKED
        if was_marked:
            self._move_row_to_position(row, num_marked - 1)
        else:
            self._move_row_to_position(row, num_marked)
        self._signal_layout_changed()


class LayoutBrowser(textual.widget.Widget):
    BINDINGS = [
        #
        tui_util.NoShow("space", "selected", "Select Layout"),
    ]

    DEFAULT_CSS = """
    #table {
        height: 1fr;
    }
"""

    def __init__(self, corpus: LayoutCorpus, current_layout_name: str | None = None, **kwargs):
        """
        Initialize the LayoutEditor widget.

        Args:
            **kwargs: Additional arguments passed to the parent Widget.
        """
        super().__init__(**kwargs)
        #
        self._corpus = corpus
        self._flags: list[bool] = []
        self._titles: list[str] = []
        self._widths: list[int] = []
        self._row_keys: list[str] = []
        self._current_layout_name = current_layout_name
        #

        self._table = self._make_all_table_layout()

    def _make_all_table_layout(self) -> textual.widgets.DataTable:
        """Create a DataTable for displaying tracks"""
        dt: textual.widgets.DataTable = textual.widgets.DataTable(
            zebra_stripes=True, cursor_type="row", id="table")
        dt.fixed_columns = 0
        dt.add_column("Mod.", width=4)
        dt.add_column("Width", width=5)
        dt.add_column("Layout Name", width=30)
        return dt

    def compose(self) -> textual.app.ComposeResult:
        yield self._table

    def _delete_and_recreate_all_rows(self, current_layout_name: str) -> None:
        """Note, this is expensive as it deletes and recreates all rows in the table."""
        table = self._table
        scroll_offset = table.scroll_offset
        with table.prevent(textual.widgets.DataTable.RowHighlighted):
            table.clear()
            rows = []
            for flag, width, title in zip(self._flags, self._widths, self._titles):
                rows.append([_FLAGS_TO_STRING[flag],
                             tui_util.TextRight(str(width)),
                             tui_util.TextLeft(title)
                             ])

            self._row_keys = table.add_rows(rows)
        # Restore the scroll offset once the rebuilt table has been laid out.
        table.scroll_to(y=scroll_offset.y, animate=False)
        table.move_cursor(row=self._titles.index(
            current_layout_name), animate=False)

    def reload(self, current_layout_name: str) -> None:
        self._titles, self._widths, self._flags = self._corpus.get_triples()
        self._delete_and_recreate_all_rows(current_layout_name)

    def update_row(self, layout_name: str) -> None:
        row = self._titles.index(layout_name)
        layout = self._corpus.get(layout_name)
        self._widths[row] = layout.total_width()
        self._flags[row] = self._corpus.has_changed(layout_name)
        self._table.update_cell_at(
            (row, 0), _FLAGS_TO_STRING[self._flags[row]])
        self._table.update_cell_at(
            (row, 1), tui_util.TextRight(str(self._widths[row])))
        self._table.update_cell_at((row, 2), tui_util.TextLeft(layout_name))

    def on_mount(self) -> None:
        self.reload(self._current_layout_name)

    def on_data_table_row_highlighted(self, event: textual.widgets.DataTable.RowHighlighted) -> None:
        if event.data_table is self._table:
            self.post_message(NewLayoutSelected(
                self._titles[event.cursor_row]))


if __name__ == "__main__":
    import argparse
    import client

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1:5000")
    args = parser.parse_args()

    gServer = client.Client(args.host)
    LAYOUT_CORPUS = layout.LayoutCorpus(gServer)

    # Create and run the app
    class _App(textual.app.App):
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

        def on_mount(self) -> None:
            self.push_screen(LayoutEditorScreen(
                LAYOUT_CORPUS, layout.DEFAULT_LAYOUT.name))

    app = _App()
    app.run()
