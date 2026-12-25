"""Input widget with query history management (used for queries)."""
import client
import textual.widgets


class QueryDB:
    def __init__(self, server: client.Client):
        self._server = server
        self._queries = []
        self._index = 0
        self._draft = ""
        self.reload()

    def reload(self):
        self._queries = self._server.QueriesRead()
        self._index = len(self._queries)
        self._draft = ""

    def add_query(self, query: str) -> None:
        query = query.strip()
        if query:
            query = self._server.QueryAdd(query)["added"]
            self._queries[:] = [q for q in self._queries if q != query]
            self._queries.append(query)
        self._index = len(self._queries)
        self._draft = ""

    def delete_query(self) -> str | None:
        if self._index == len(self._queries):
            return None
        self._server.QueryDelete(self._queries[self._index])
        del self._queries[self._index]
        if not self._queries:
            self._index = 0
            return self._draft
        elif self._index == 0:
            return self._queries[self._index]
        else:
            self._index -= 1
            return self._queries[self._index]

    def get_queries(self) -> list[str]:
        return self._queries[:]

    def previous_query(self, draft: str) -> str | None:
        if self._index == 0:
            return None
        if self._index == len(self._queries):
            self._draft = draft
        self._index -= 1
        return self._queries[self._index]

    def next_query(self) -> str | None:
        if self._index == len(self._queries):
            return None
        self._index += 1
        if self._index == len(self._queries):
            return self._draft
        else:
            return self._queries[self._index]


class InputWithHistory(textual.widgets.Input):
    """Input with navigation through successful queries."""
    BINDINGS = [
        ("up", "previous_query", "Prev Query"),
        ("down", "next_query", "Next Query"),
        ("alt+delete", "delete_query", "Delete Query"),

    ]

    def __init__(self, query_db: QueryDB, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._query_db = query_db

    def get_input(self) -> str:
        return self.value

    def record_good_query(self, query: str) -> None:
        self._query_db.add_query(query)

    def action_previous_query(self) -> None:
        query = self._query_db.previous_query(self.value)
        if query is not None:
            self.value = query
            self.cursor_position = len(query)

    def action_next_query(self) -> None:
        query = self._query_db.next_query()
        if query is not None:
            self.value = query
            self.cursor_position = len(query)

    def action_delete_query(self) -> None:
        query = self._query_db.delete_query()
        if query is not None:
            self.value = query
            self.cursor_position = len(query)
