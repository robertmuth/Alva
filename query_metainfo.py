#!/usr/bin/env python3
"""

## Example Queries


* TRUE
* FALSE
* UNDEF
* @2000-10-11T9:09
* @5d5s
* #333
* $cool IS xxx
* $cool REGEX:d xxx
* $cool CONTAINS:c xxx
* $cool GLOB:e xxx
* $cool == UNDEF

"""

import collections
import datetime
import logging
import time

import metadata
import query_engine
import query_parse


FIELDS = {
    "$filename": (metadata.FILENAME, str),
    "$file_modification_date": (metadata.FILE_MODIFICATION_DATE,
                                datetime.datetime),
    "$file_creation_date": (metadata.FILE_CREATION_DATE,
                            datetime.datetime),
    #
    "$file_size": (metadata.FILE_SIZE, int),
    "$sample_rate": (metadata.SAMPLE_RATE, int),
    "$sample_bits": (metadata.SAMPLE_BITS, int),
    "$codec": (metadata.CODEC, str),
    "$track": (metadata.TRACK, int),
    #
    "$duration": (metadata.DURATION, datetime.timedelta),
    "$bpm": (metadata.BPM, float),
    "$publish_date": (metadata.PUBLISH_DATE, datetime.datetime),
    #
    "$track_peak": (metadata.TRACK_PEAK, float),
    "$album_peak": (metadata.ALBUM_PEAK, float),
    "$track_gain": (metadata.TRACK_GAIN, float),
    "$album_gain": (metadata.ALBUM_GAIN, float),

    "$artist": (metadata.ARTIST, str),
    "$composer": (metadata.COMPOSER, str),
    "$comment": (metadata.COMMENT, str),
    "$title": (metadata.TITLE, str),
    "$album": (metadata.ALBUM, str),
    "$genre": (metadata.GENRE, str),
    "$language": (metadata.LANGUAGE, str),
}


class MyRecord(query_engine.Record):
    def __init__(self, mi, extra):
        self.mi = mi
        self.extra = extra

    def get_field(self, name: str) -> int | float | str | datetime.datetime | datetime.timedelta:
        if name in self.extra:
            return self.extra[name]
        index, kind = FIELDS.get(name, (None, None))
        if index is not None:
            value = self.mi[index]
            if value is None:
                return None
            if kind is str:
                return value
            elif kind is int:
                return int(value)
            elif kind is float:
                return float(value)
            elif kind is datetime.datetime:
                return metadata.StrToDatetime(value)
            elif kind is datetime.timedelta:
                return metadata.StrToTimedelta(value)
            assert False, f"unsupported field {name} of kind {kind}"
        assert False

    def get_fun(self, name: str):
        raise NotImplementedError("get_fun is not implemented")


def MakeSimpleQuery(value_node, kind):
    conds = []
    for field_name, (_, field_kind) in FIELDS.items():
        if field_kind is not kind:
            continue
        field = query_engine.Id(field_name)
        test = query_engine.ExprMatch(
            query_engine.EXPR_MATCH_KIND.CONTAINS, field, value_node, False, False)
        conds.append(test)

    return query_engine.ExprOr(conds)


def RewriteQueryExpandingSyntacticalSugar(query_expr):
    if isinstance(query_expr, query_engine.ValString):
        return MakeSimpleQuery(query_expr, str)
    elif isinstance(query_expr, query_engine.ExprAnd):
        for i, expr in enumerate(query_expr.exprs):
            query_expr.exprs[i] = RewriteQueryExpandingSyntacticalSugar(expr)
        return query_expr
    elif isinstance(query_expr, query_engine.ExprOr):
        for i, expr in enumerate(query_expr.exprs):
            query_expr.exprs[i] = RewriteQueryExpandingSyntacticalSugar(expr)
        return query_expr
    elif isinstance(query_expr, query_engine.ExprNot):
        query_expr.expr = RewriteQueryExpandingSyntacticalSugar(query_expr.expr)
        return query_expr
    else:
        return query_expr


def QueryTracks(query_str: str, tracks: collections.abc.Iterable[metadata.TrackRecord]) -> list[str]:
    query_str = query_str.strip()
    logging.info("Query string: %s", query_str)
    if not query_str:
        raise ValueError("Query string is empty")
    tokens = list(query_parse.Tokenize(query_str))
    for t in tokens:
        logging.info("Token: %s", t)
    query_expr = query_parse.Parser(tokens).parse()
    logging.info("Query expression before rewriting: %s", query_expr)
    query_expr = RewriteQueryExpandingSyntacticalSugar(query_expr)
    logging.info("Query expression after rewriting: %s", query_expr)
    out = []
    processed = 0
    extra = {"$now": datetime.datetime.now()}
    start = time.perf_counter()
    for rec in tracks:
        processed += 1
        try:
            res = query_expr.eval(MyRecord(rec, extra))
        except Exception as ex:
            logging.error("Error evaluating track: %s", ex[metadata.FILENAME])
            return []
        if not isinstance(res, bool):
            logging.warning("Result for track %d is not a boolean: %s", i, res)
            break
        if res:
            # print(f"Track {i} matches the query: {ALL_TRACKS[i]}")
            out.append(rec[metadata.FILENAME])
    end = time.perf_counter()
    logging.info("Processed %d matched %d, evaluation time %f secs",
                 processed, len(out), end - start)
    return out


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.DEBUG,
                        format="%(asctime)s %(levelname)s %(message)s")

    ALL_TRACKS = list(metadata.ReadJsonDB(sys.argv[1]).values())
    # for t in ALL_TRACKS:
    #    print(t)
    logging.info("Loaded %d tracks from JSON DB", len(ALL_TRACKS))
    print("Enter your queries:")
    for q in sys.stdin:
        print("")
        print(q)
        out = QueryTracks(q, ALL_TRACKS)
        print("Matching tracks: %d" % len(out))
        for n, rec in enumerate(out):
            print(f"{n}: {rec}")
        print("Enter your queries:")
