
"""Membership widget for showing playlists containing a giventrack."""
import textual
#
import textual.widgets
import textual.message
import textual.screen

class OpenMemberPlaylist(textual.message.Message):

        def __init__(self, playlist: str, track: str) -> None:
            self.playlist = playlist
            self.track = track
            super().__init__()

class MembershipScreen(textual.screen.ModalScreen):
    """Show the playlists containing a track."""

    BINDINGS = [
        ("escape", "quit", "Close"),
        ("l", "quit", "Close"),
    ]

    DEFAULT_CSS = """
    MembershipScreen { align: center middle; }
    MembershipScreen > Vertical {
        border: round $primary;
        width: 50%;
        height: 50%;
    }
    """

    HELP = "Show the playlists containing a track"

    def __init__(self, track: str, playlists: list[str], **kwargs):
        super().__init__(**kwargs)
        self._track = track
        self._playlists = playlists

    def compose(self) -> textual.app.ComposeResult:
        with textual.containers.Vertical(id="memberships"):
            yield textual.widgets.DataTable(cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        self.query_one("#memberships").border_title = self._track
        table = self.query_one(textual.widgets.DataTable)
        table.add_column("Playlist")
        for playlist in self._playlists:
            table.add_row(playlist)

    def on_data_table_row_selected(self, _event: textual.widgets.DataTable.RowSelected) -> None:
        table = self.query_one(textual.widgets.DataTable)
        if table.cursor_row is not None:
            playlist = self._playlists[table.cursor_row]
            self.post_message(OpenMemberPlaylist(playlist, self._track))

    def action_quit(self) -> None:
        self.dismiss()
