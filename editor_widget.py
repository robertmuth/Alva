"""Metadata editor widget for editing track metadata."""

import copy
import dataclasses

import mutagen
import textual.app
import textual.binding
import textual.containers
import textual.screen
import textual.widgets
import textual.widget
#
import metadata_cache


def _convert_to_set(metadata: dict[str, list[str]]) -> dict[str, set[str]]:
    return {key: set(values) for key, values in metadata.items()}


@dataclasses.dataclass
class Diff:
    tag: str
    values: set[str]
    count: int


METADATA_DB = dict[str, dict[str, list[str]]]


def _GetMetadataForFile(filename: str) -> dict[str, list[str]]:
    audio = mutagen.File(filename, easy=True)
    if audio is None:
        raise ValueError(f"Unsupported or unrecognized file: {filename}")
    return {key: list(audio[key]) for key in audio.keys()}


def _GetMetadataForFiles(filenames: set[str]) -> METADATA_DB:
    return {f:  _GetMetadataForFile(f) for f in filenames}


def _ComputeDiffsForOneTag(out: list[Diff], tag: str, num_tracks: int, values: list[set[str]]) -> None:
    histogram: dict[str, int] = {}
    for value_set in values:
        for value in value_set:
            histogram[value] = histogram.get(value, 0) + 1

    rest = set()
    rest_count = 0
    for value, count in histogram.items():
        if count == num_tracks:
            out.append(Diff(tag, {value}, count))
        elif count > 1:
            out.append(Diff(tag, {value}, count))
        else:
            rest.add(value)
            rest_count += count
    if rest:
        out.append(Diff(tag, rest, count=rest_count))


def _ComputeDiffs(metadata: METADATA_DB, ordered_tags: list[str]) -> list[Diff]:
    metadata_set = {k: _convert_to_set(
        v) for k, v in metadata.items()}
    num_tracks = len(metadata_set)
    tags_present = set(t for tags in metadata_set.values() for t in tags)
    diffs = []
    for tag in ordered_tags:
        if tag not in tags_present:
            continue
        values = [d.get(tag, set()) for d in metadata_set.values()]
        _ComputeDiffsForOneTag(diffs, tag, num_tracks, values)
    return diffs


def _ExtendOrAddDiff(metadata: METADATA_DB, diff: Diff) -> None:
    assert len(diff.values) == 1
    v = next(iter(diff.values))
    for d in metadata.values():
        old_list = d.setdefault(diff.tag, [])
        if v not in old_list:
            old_list.append(v)


def _ChangeDiff(metadata: METADATA_DB, diff: Diff, new_val) -> None:
    assert len(diff.values) == 1
    v = next(iter(diff.values))
    for d in metadata.values():
        old_list = d.get(diff.tag)
        if not old_list:
            continue
        new_list = []
        for old_val in old_list:
            new_list.append(new_val if old_val == v else old_val)
        d[diff.tag] = new_list


def _DeleteDiff(metadata: METADATA_DB, diff: Diff) -> None:
    for d in metadata.values():
        old_list = d.get(diff.tag)
        if old_list is None:
            continue
        new_list = []
        for v in old_list:
            if v in diff.values:
                continue
            new_list.append(v)
        if len(new_list) != len(old_list):
            d[diff.tag] = new_list


class MetadataRow(textual.widget.Widget):
    DEFAULT_CSS = """
    MetadataRow {
        height: 3;
    }

    #row {
        height: 3;
    }


    #key {
        width: 30;
        padding: 1 1;
    }

    #input {
        width: 1fr;
    }

    #readonly {
        align: left middle;
        padding-left: 2;
        padding: 1 0 1 6;
        width: 1fr;
    }

    #extend {
        padding-left: 1;
        margin-right: 1;
    }

    #remove {
        padding-left: 1;
    }
"""

    def __init__(self, diff: Diff, num_tracks: int):
        super().__init__()
        self.diff = diff
        self.num_tracks = num_tracks
        if len(diff.values) > 1:
            self.maybe_input = textual.widgets.Label(
                "Values differ across tracks", id="readonly")
        else:
            if not diff.values:
                v = ""
            else:
                v = next(iter(diff.values))
            self.maybe_input = textual.widgets.Input(
                value=v, id="input", placeholder="Enter value")

    def compose(self) -> textual.app.ComposeResult:
        diff = self.diff
        with textual.containers.Horizontal(id="row"):
            yield textual.widgets.Label(f"{diff.tag} [{diff.count}]", id="key")
            yield self.maybe_input
            if diff.count < self.num_tracks and len(self.diff.values) == 1:
                n = self.num_tracks - diff.count
                yield textual.widgets.Button(f"Extend {n}", id="extend")
            yield textual.widgets.Button(f"Remove {diff.count}", id="remove")

    def maybe_focus(self) -> bool:
        if isinstance(self.maybe_input, textual.widgets.Input):
            self.maybe_input.focus()


def _MetaDiffers(a: dict[str, list[str]], b: dict[str, list[str]]) -> bool:
    if len(a) != len(b):
        return True
    for key, values in a.items():
        if key not in b or b[key] != values:
            return True
    return False


def _UpdateAudioForOneFile(audio: str, orig: dict[str, list[str]], now: dict[str, list[str]]) -> bool:
    md_disk = {k: list(v) for k, v in audio.items()}
    if _MetaDiffers(md_disk, orig):
        # file has changed on disk since we last read it
        return False

    if not _MetaDiffers(md_disk, now):
        # no changes to apply
        return False

    # deletions
    for key in md_disk:
        if key not in now:
            del audio[key]
    for key, values in now.items():
        if key not in md_disk or md_disk[key] != values:
            audio[key] = values

    return True


class MetadataEditor(textual.screen.ModalScreen[bool]):
    BINDINGS = [
        textual.binding.Binding("ctrl+s", "save", "Save", priority=True),
        ("escape", "cancel", "Cancel"),
    ]

    DEFAULT_CSS = """
    MetadataEditor {
        align: center middle;
    }

    MetadataEditor > #metadata-editor {
        width: 90%;
        height: 90%;
        border: round $primary;
    }


    MetadataEditor #metadata-add {
        width: 1fr;
        height: 3;
    }
    MetadataEditor #metadata-key-select {
        width: 1fr;
    }

    MetadataEditor #metadata-status {
        height: 1;
    }
    """

    HELP = "Edit metadata for the selected track"

    def __init__(self, filenames: set[str]):
        super().__init__()
        if not filenames:
            raise ValueError("At least one filename is required")
        self._valid_keys = list(metadata_cache.IMPORTANT_TAGS) + [t for t in metadata_cache.EASY_TAGS
                                                                  if t not in metadata_cache.IMPORTANT_TAGS]
        self.filenames = list(filenames)
        self._metadata_db = _GetMetadataForFiles(filenames)
        self._metadata_db_orig = copy.deepcopy(self._metadata_db)

        self._rows: list[MetadataRow] = []

        self._dirty = False
        #
        self._row_container = textual.containers.VerticalScroll(
            id="metadata-fields")
        self._status = textual.widgets.Label("", id="metadata-status")
        self._tag = textual.widgets.Select(
            [(key, key) for key in self._valid_keys],
            prompt="Choose a key", id="metadata-key-select")

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical(id="metadata-editor"):
            with self._row_container:
                yield from self._rows
            with textual.containers.Horizontal(id="metadata-add"):
                yield self._tag
                yield textual.widgets.Button("Add", id="metadata-add-button")
            yield self._status
            yield textual.widgets.Footer()

    def _update_rows(self) -> None:
        for row in self._rows:
            row.remove()
        self._rows.clear()
        diffs = _ComputeDiffs(self._metadata_db, self._valid_keys)
        self._rows = [MetadataRow(diff, len(self.filenames)) for diff in diffs]
        for row in self._rows:
            self._row_container.mount(row)
        if self._rows:
            self._rows[0].maybe_focus()

    def on_mount(self) -> None:
        title = (self.filenames[0] if len(self.filenames) == 1
                 else f"{len(self.filenames)} tracks")
        self.query_one("#metadata-editor").border_title = title
        self._update_rows()

    def _set_status(self, message: str) -> None:
        self._status.update(message)

    def on_button_pressed(self, event: textual.widgets.Button.Pressed) -> None:
        if event.button.id == "metadata-save":
            self.action_save()
        elif event.button.id == "metadata-add-button":
            self._add_row()
        elif event.button.id == "remove":
            diff: Diff = event.button.parent.parent.diff
            self._dirty = True
            _DeleteDiff(self._metadata_db, diff)
            self._update_rows()
            self._set_status(f"[{diff.tag}] Removed")

        elif event.button.id == "extend":
            diff: Diff = event.button.parent.parent.diff
            self._dirty = True
            _ExtendOrAddDiff(self._metadata_db, diff)
            self._update_rows()
            self._set_status(f"[{diff.tag}] Extended")

    def on_input_submitted(self, event: textual.widgets.Input.Submitted) -> None:
        diff: Diff = event.input.parent.parent.diff
        new_val = event.value
        if not new_val:
            self._set_status(f"[{diff.tag}] New value cannot be empty")
            return

        self._dirty = True
        if not diff.values:
            diff.values.add(new_val)
            _ExtendOrAddDiff(self._metadata_db, diff)
            self._update_rows()
            self._set_status(f"[{diff.tag}] Added new value: {new_val}")
            return
        old_val = next(iter(diff.values))
        _ChangeDiff(self._metadata_db, diff, new_val)
        self._update_rows()
        self._set_status(f"[{diff.tag}] Submitted {old_val} -> {event.value} {event.input.id}")


    def _add_row(self) -> None:
        key = self._tag.value
        if not isinstance(key, str):
            self._set_status("Choose a metadata key first")
            return
        num_tracks = len(self.filenames)
        row = MetadataRow(Diff(key, set(), num_tracks), num_tracks)
        self._rows.append(row)
        self._row_container.mount(row)
        self._set_status(f"Added row for {key}")
        row.maybe_focus()

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_save(self) -> None:
        if not self._dirty:
            self.dismiss(False)
            return

        saved = 0
        for filename in self._metadata_db:
            md_orig = self._metadata_db_orig[filename]
            md_now = self._metadata_db[filename]
            audio: mutagen.File = mutagen.File(filename, easy=True)
            if audio is None:
                self._set_status(f"Unsupported or unrecognized file: {filename}")
                return
            if _UpdateAudioForOneFile(audio, md_orig, md_now):
                saved += 1
                audio.save()
            else:
                self._set_status(f"No changes for {filename}")


        self.dismiss(saved > 0)
