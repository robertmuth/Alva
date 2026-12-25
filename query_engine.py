import dataclasses
import enum
import datetime
from typing import Any
import re
import unicodedata
import fnmatch


class Record:

    def get_field(self, name: str) -> Any:
        raise NotImplementedError

    def get_fun(self, name: str) -> Any:
        raise NotImplementedError


@enum.unique
class EXPR_BIN_KIND(enum.Enum):
    """same type two operand expressions"""
    INVALID = 0
    ADD = enum.auto()
    SUB = enum.auto()
    DIV = enum.auto()
    MUL = enum.auto()
    MOD = enum.auto()
    MIN = enum.auto()
    MAX = enum.auto()


@enum.unique
class EXPR_CMP_KIND(enum.Enum):
    """same type two operand expressions"""
    INVALID = 0
    EQ = enum.auto()
    NE = enum.auto()
    LT = enum.auto()
    LE = enum.auto()
    GT = enum.auto()
    GE = enum.auto()


@enum.unique
class EXPR_MATCH_KIND(enum.Enum):
    """same type two operand expressions"""
    INVALID = 0
    IS = enum.auto()
    CONTAINS = enum.auto()
    REGEX = enum.auto()
    GLOB = enum.auto()


@dataclasses.dataclass()
class Id:
    """ '$' prefix """
    name: str

    def eval(self, rec: Record) -> Any:
        return rec.get_field(self.name)


@dataclasses.dataclass()
class ValUndef:
    def eval(self, _rec: Record) -> Any:
        return None


@dataclasses.dataclass()
class ValNumber:
    """ '#' prefix """
    val: int | float

    def eval(self, _rec: Record) -> int | float:
        return self.val


@dataclasses.dataclass()
class ValBool:
    """ '#' prefix """
    val: bool

    def eval(self, _rec: Record) -> bool:
        return self.val


@dataclasses.dataclass()
class ValDuration:
    """ '@' prefix  1d5m2s """
    val: datetime.timedelta

    def eval(self, _rec: Record) -> datetime.timedelta:
        return self.val


@dataclasses.dataclass()
class ValDate:
    """ '@'prefix  2011-11-11T11:11:11.111 """
    val: datetime.datetime

    def eval(self, rec: Record) -> datetime.datetime:
        return self.val


@dataclasses.dataclass()
class ValString:
    val: str

    def eval(self, _rec: Record) -> str:
        return self.val


@dataclasses.dataclass()
class ExprCall:
    callee: str
    args: list

    def eval(self, rec) -> Any:
        params = [x.eval(rec) for x in self.args]
        return rec.get_fun(self.callee)(*params)


@dataclasses.dataclass()
class ExprParen:
    expr: Any

    def eval(self, rec: Record) -> Any:
        return self.expr.eval(rec)


@dataclasses.dataclass()
class ExprNot:
    expr: Any

    def eval(self, rec: Record) -> bool:
        e = self.expr.eval(rec)
        if e is None:
            e = False
        assert isinstance(e, bool)
        return not e


@dataclasses.dataclass()
class ExprOr:
    exprs: list[Any]

    def eval(self, rec: Record) -> bool:
        for e in self.exprs:
            res = e.eval(rec)
            if res is None:
                continue
            assert isinstance(res, bool)
            if res:
                return True
        return False


@dataclasses.dataclass()
class ExprAnd:
    exprs: list[Any]

    def eval(self, rec: Record) -> bool:
        for e in self.exprs:
            res = e.eval(rec)
            if res is None:
                return False
            assert isinstance(res, bool)
            if not res:
                return False
        return True


@dataclasses.dataclass()
class ExprBin:
    kind: EXPR_BIN_KIND
    lhs: Any
    rhs: Any

    def eval(self, rec: Record) -> Any:
        e1 = self.lhs.eval(rec)
        if e1 is None:
            return None
        assert isinstance(
            e1, (int, float, datetime.datetime, datetime.timedelta))
        e2 = self.rhs.eval(rec)
        if e2 is None:
            return None
        assert isinstance(
            e1, (int, float, datetime.datetime, datetime.timedelta))

        if self.kind == EXPR_BIN_KIND.ADD:
            return e1 + e2
        elif self.kind == EXPR_BIN_KIND.SUB:
            return e1 - e2
        elif self.kind == EXPR_BIN_KIND.MUL:
            return e1 * e2
        elif self.kind == EXPR_BIN_KIND.DIV:
            if e2 == 0:
                raise ValueError("Division by zero")
            return e1 / e2
        elif self.kind == EXPR_BIN_KIND.MOD:
            if e2 == 0:
                raise ValueError("Modulo by zero")
            return e1 % e2
        elif self.kind == EXPR_BIN_KIND.MIN:
            return min(e1, e2)
        elif self.kind == EXPR_BIN_KIND.MAX:
            return max(e1, e2)
        else:
            raise ValueError(f"Unknown binary operation: {self.kind}")


@dataclasses.dataclass()
class ExprCmp:
    kind: EXPR_CMP_KIND
    lhs: Any
    rhs: Any

    def eval(self, rec: Record) -> bool:
        e1 = self.lhs.eval(rec)
        e2 = self.rhs.eval(rec)

        if e1 is None and e2 is None:
            return self.kind == EXPR_CMP_KIND.EQ
        if e1 is None or e2 is None:
            return self.kind == EXPR_CMP_KIND.NE
        assert isinstance(
            e1, (int, float, datetime.datetime, datetime.timedelta)), f"unexpected type for e1: {type(e1)}"
        assert isinstance(
            e2, (int, float, datetime.datetime, datetime.timedelta)), f"unexpected type for e2: {type(e2)}"

        if self.kind == EXPR_CMP_KIND.EQ:
            return e1 == e2
        elif self.kind == EXPR_CMP_KIND.NE:
            return e1 != e2
        elif self.kind == EXPR_CMP_KIND.LT:
            return e1 < e2
        elif self.kind == EXPR_CMP_KIND.LE:
            return e1 <= e2
        elif self.kind == EXPR_CMP_KIND.GT:
            return e1 > e2
        elif self.kind == EXPR_CMP_KIND.GE:
            return e1 >= e2
        else:
            raise ValueError(f"unexpected op {self.kind}")


@dataclasses.dataclass()
class ExprMatch:
    kind: EXPR_MATCH_KIND
    lhs: Any
    rhs: Any
    case_sensitive: bool   # :c
    diacritics_sensitive: bool  # :d

    def eval(self, rec: Record) -> bool:

        haystack = str(self.lhs.eval(rec))
        if haystack is None:
            return False
        needle = str(self.rhs.eval(rec))
        assert isinstance(needle, str)
        # Normalize strings based on diacritics sensitivity
        if not self.diacritics_sensitive:
            haystack = unicodedata.normalize('NFD', haystack).encode(
                'ascii', 'ignore').decode('utf-8')
            if self.kind != EXPR_MATCH_KIND.REGEX:
                needle = unicodedata.normalize('NFD', needle).encode(
                    'ascii', 'ignore').decode('utf-8')

        # Apply case sensitivity
        if not self.case_sensitive:
            haystack = haystack.lower()
            if self.kind != EXPR_MATCH_KIND.REGEX:
                needle = needle.lower()

        if self.kind == EXPR_MATCH_KIND.IS:
            return haystack == needle
        elif self.kind == EXPR_MATCH_KIND.CONTAINS:
            return needle in haystack
        elif self.kind == EXPR_MATCH_KIND.REGEX:
            m = re.search(needle, haystack)
            return False if m is None else True
        elif self.kind == EXPR_MATCH_KIND.GLOB:
            return fnmatch.fnmatch(haystack, needle)
        else:
            raise ValueError(f"Unknown match operation: {self.kind}")


def Eval(rec, expr) -> bool:
    return expr.eval(rec)
