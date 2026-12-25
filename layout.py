"""Column layout management for the DataTables displaying the track metadata."""
import metadata
import client


DEFAULT_LAYOUT_WIDTH = 6
LAYOUT_FIELDS = {field[0] for field in metadata.FIELDS}


class Layout:
    def __init__(self, name: str, columns_and_widths: list[tuple[str, int]]):
        self.name = name
        self.titles_and_widths = columns_and_widths

    def total_width(self) -> int:
        return sum(width for _, width in self.titles_and_widths)

    def has_changed(self, other) -> bool:
        if self.name != other.name:
            return True
        if len(self.titles_and_widths) != len(other.titles_and_widths):
            return True
        for (t1, w1), (t2, w2) in zip(self.titles_and_widths, other.titles_and_widths):
            if t1 != t2 or w1 != w2:
                return True
        return False

    def get_triples(self) -> tuple[list[str], list[int], list[bool]]:
        names = [name for name, _ in self.titles_and_widths]
        rest = list(LAYOUT_FIELDS - set(names))

        widths = [width for _, width in self.titles_and_widths] + \
            [DEFAULT_LAYOUT_WIDTH for _ in rest]
        flags = [True for _ in self.titles_and_widths] + [False for _ in rest]
        names += rest
        return names, widths, flags

    def update_from_triples(self, names: list[str], widths: list[int], flags: list[bool]) -> None:
        new_titles_and_widths = [
            (name, width) for name, width, flag in zip(names, widths, flags) if flag]
        self.titles_and_widths = new_titles_and_widths

    def Clone(self, name: str | None = None) -> "Layout":
        return Layout(name or self.name, self.titles_and_widths.copy())


DEFAULT_LAYOUT = Layout("Default", [
    ("memberships", 3),
    ("title", 50),
    ("album", 50),
    ("artist", 50),
    ("duration", 10),
    ("language", 10),
    ("bpm", 5)])


def SanityCheckLayoutData(data):
    if not isinstance(data, dict):
        raise ValueError("Layout corpus JSON must be an object.")

    for name, columns in data.items():
        if not isinstance(name, str) or not isinstance(columns, list):
            raise ValueError(
                "Each layout must map a name to a list of columns.")

        for column in columns:
            if (
                not isinstance(column, list)
                or len(column) != 2
                or not isinstance(column[0], str)
                or not isinstance(column[1], int)
            ):
                raise ValueError(
                    f"Invalid column definition in layout '{name}'.")


class LayoutCorpus:
    def __init__(self, server: client.Client):
        self._server = server
        data = server.LayoutsRead()
        SanityCheckLayoutData(data)

        self.original_layouts: dict[str, Layout] = {
            k: Layout(k, v) for k, v in data.items()}
        self.layouts: dict[str, Layout] = {
            k: v.Clone() for k, v in self.original_layouts.items()}

    def get(self, name: str) -> Layout:
        return self.layouts[name]

    def get_original(self, name: str) -> Layout:
        return self.original_layouts[name]

    def has_changed(self, name: str) -> bool:
        return self.layouts[name].has_changed(self.original_layouts[name])

    def get_triples(self) -> tuple[list[str], list[int], list[bool]]:
        names = []
        changed = []
        size = []
        for name, layout in sorted(self.layouts.items()):
            names.append(name)
            changed.append(self.has_changed(name))
            size.append(layout.total_width())
        return names, size, changed

    def rename(self, old_name: str, new_name: str) -> None:
        if old_name not in self.layouts:
            raise KeyError(f"Layout '{old_name}' does not exist.")
        if new_name in self.layouts:
            raise KeyError(f"Layout '{new_name}' already exists.")
        layout = self.layouts.pop(old_name)
        layout.name = new_name
        self.layouts[new_name] = layout
        layout = self.original_layouts.pop(old_name)
        layout.name = new_name
        self.original_layouts[new_name] = layout

    def clone(self, name: str) -> Layout:
        old_layout = self.layouts[name]
        new_name = name + " copy"
        if new_name in self.layouts:
            raise KeyError(f"Layout '{new_name}' already exists.")
        cloned_layout = old_layout.Clone(new_name)
        self.original_layouts[new_name] = cloned_layout
        self.layouts[new_name] = cloned_layout
        return cloned_layout

    def commit(self, name: str) -> None:
        if name not in self.layouts:
            raise KeyError(f"Layout '{name}' does not exist.")
        self.original_layouts[name] = self.layouts[name].Clone()
        self._server.LayoutUpdate(name, self.layouts[name].titles_and_widths)

    def revert(self, name: str) -> Layout:
        if name not in self.layouts:
            raise KeyError(f"Layout '{name}' does not exist.")
        self.layouts[name] = self.original_layouts[name].Clone()
        return self.layouts[name]

    def default_layout(self) -> Layout | None:
        default = self.layouts.get(DEFAULT_LAYOUT.name)
        if default is not None:
            return default
        return next(iter(self.layouts.values()), None)
