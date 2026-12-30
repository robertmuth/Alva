import functools
import json
from typing import Callable, ParamSpec, TypeVar, Any
import logging

#
import PIL
import PIL.Image
import textual.widgets
import textual.binding
import textual.app
import textual.containers
import textual.screen
import rich.text
import textual_image.widget
#
import layout
import metadata
import client


class ImageScreen(textual.screen.ModalScreen[None]):
    """Display an image until Escape is pressed."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, image: PIL.Image.Image) -> None:
        super().__init__()
        self._image = image

    def compose(self) -> textual.app.ComposeResult:
        yield textual_image.widget.Image(self._image)

    def action_close(self) -> None:
        self.dismiss()


class ConfirmScreen(textual.screen.ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen > Vertical {
        width: 60; height: auto; border: thick $primary; padding: 1 2;
        background: $surface;
    }
    ConfirmScreen Horizontal { height: auto; }
    #label { width: 100%; height: 3; content-align: center middle; text-align: center; }
    #spacer1 { width: 1fr; }
    #spacer2 { width: 3; }
    #spacer3 { width: 1fr; }
    """
    BINDINGS = [
        ("escape", "cancel", "Cancel"),
        ("y", "confirm", "Confirm")
    ]

    def __init__(self, label: str = "Are you sure?", yes_label: str = "Yes", no_label: str = "No"):
        super().__init__()
        self._label = label
        self._yes_label = yes_label
        self._no_label = no_label

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical():
            yield textual.widgets.Label(self._label, id="label")
            with textual.containers.Horizontal():
                yield textual.widgets.Label("", id="spacer1")
                yield textual.widgets.Button(self._no_label, id="cancel")
                yield textual.widgets.Label("", id="spacer2")
                yield textual.widgets.Button(self._yes_label, id="confirm")
                yield textual.widgets.Label("", id="spacer3")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_confirm(self) -> None:
        self.dismiss(True)

    def on_button_pressed(self, event: textual.widgets.Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")


def TextRight(text: str):
    return rich.text.Text(text, justify="right", no_wrap=True)


def TextLeft(text: str):
    return rich.text.Text(text, justify="left", no_wrap=True)


def NoShow(a, b, c):
    return textual.binding.Binding(a, b, c, show=False)


def get_label_text(label: rich.text.Text | str) -> str:
    if isinstance(label, rich.text.Text):
        return label.plain
    assert isinstance(
        label, str), f"Label must be a string but is {type(label)}"
    return str(label)


def set_label_text(label: rich.text.Text | str, text: str) -> rich.text.Text | str:
    if isinstance(label, rich.text.Text):
        label.plain = text
        return label
    assert isinstance(
        label, str), f"Label must be a string but is {type(label)}"
    return str(text)


FIRST_COLUMN_KEY = "@"

ACTIVE_COL_MARKER = "●"

TRACK_ROWS_CLIPBOARD_TAG = "track_rows"


class Clipboard:
    def __init__(self, server: client.Client) -> None:
        self._server = server
        self._data: dict[str, str] = {}

    def set(self, tag: str, rows: Any) -> None:
        self._server.ClipboardSet(tag, json.dumps(rows))

    def get(self, tag: str) -> Any:
        return json.loads(self._server.ClipboardGet(tag))


def swap_columns(table: textual.widgets.DataTable, i, j):
    cols_loc = table._column_locations
    key_i = cols_loc.get_key(i)
    key_j = cols_loc.get_key(j)
    del cols_loc[key_i]
    del cols_loc[key_j]
    cols_loc[key_i] = j
    cols_loc[key_j] = i
    table._update_count += 1
    table.refresh(repaint=True, layout=True)


class HeaderSelection:

    def __init__(self, layout: layout.Layout, reporter):
        self._layout = layout
        self._active_col_key = None
        self._reporter = reporter

    def get_column_titles_and_widths(self) -> list[tuple[str, str, int]]:
        out = []
        for tag, width in self._layout.titles_and_widths:
            out.append((tag.capitalize().replace("_", " "), tag, width))
        return out

    def get_active_col_key(self) -> textual.widgets.DataTable.ColumnKey | None:
        return self._active_col_key

    def get_col_ids(self) -> list[int]:
        return [
            metadata.TAG_NAME_TO_TAG_NO[tag]
            for tag, _ in self._layout.titles_and_widths
        ]

    def get_current_layout(self) -> layout.Layout:
        return self._layout

    def header_selection(self, event: textual.widgets.DataTable.HeaderSelected) -> None:
        table = event.data_table
        col_key = event.column_key
        column = table.columns.get(col_key)
        if column is None:
            logging.error(f"Column not found for col_key={col_key.value}")
            return
        title = get_label_text(column.label)
        if title.startswith(ACTIVE_COL_MARKER):
            title = title[1:]
            column.label = set_label_text(column.label, title)
            self._active_col_key = None
        else:
            for col in table.columns.values():
                t = get_label_text(col.label)
                if col is column:
                    title = ACTIVE_COL_MARKER + t
                    col.label = set_label_text(col.label, title)
                elif t.startswith(ACTIVE_COL_MARKER):
                    col.label = set_label_text(col.label, t[1:])
            self._active_col_key = col_key
        # DataTable caches rendered lines keyed by _update_count; bumping it
        # invalidates the cache so the new header label is actually rendered.
        if self._reporter is not None:
            self._reporter(
                f"Header (un)selected: col_key={col_key.value} new-title={title}")
        table._update_count += 1
        table.refresh(repaint=True, layout=True)

    def resize_column(self, table: textual.widgets.DataTable, delta: int) -> None:
        col_key = self.get_active_col_key()
        col_index = table._column_locations.get(col_key) - 1
        column = table.columns.get(col_key)
        if column is None:
            return
        min_width = 6
        current_width = column.width
        new_width = max(min_width, current_width + delta)
        tag, _ = self._layout.titles_and_widths[col_index]
        self._layout.titles_and_widths[col_index] = (tag, new_width)
        column.width = new_width
        table._update_count += 1
        table.refresh(repaint=True, layout=True)
        if self._reporter is not None:
            self._reporter(
                f"Resized column: col_key={col_key.value} delta={delta} new_width={new_width}")

    def move_column_right(self, table: textual.widgets.DataTable) -> None:
        col_key = self.get_active_col_key()
        if col_key is None:
            return
        cols_loc = table._column_locations
        col_pos = cols_loc.get(col_key)
        if col_pos == len(cols_loc) - 1:
            return
        columns = self._layout.titles_and_widths
        columns[col_pos - 1], columns[col_pos] = columns[col_pos], columns[col_pos - 1]
        swap_columns(table, col_pos, col_pos + 1)

    def move_column_left(self, table: textual.widgets.DataTable) -> None:
        col_key = self.get_active_col_key()
        if col_key is None:
            return
        cols_loc = table._column_locations
        col_pos = cols_loc.get(col_key)
        if col_pos == 1:
            return
        columns = self._layout.titles_and_widths
        columns[col_pos - 1], columns[col_pos] = columns[col_pos], columns[col_pos - 1]
        swap_columns(table, col_pos, col_pos - 1)


P = ParamSpec("P")
R = TypeVar("R")


def log_entry_exit(func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        logging.info(
            f"Entering '{func.__name__}' | args={args}, kwargs={kwargs}")
        try:
            result = func(*args, **kwargs)
            logging.info(f"Exiting '{func.__name__}' | result={result}")
            return result
        except Exception as e:
            logging.exception(f"Exception in '{func.__name__}': {e}")
            raise
    return wrapper
