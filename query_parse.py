"""Expression parser for the queries using Pratt parsing.

Parses query strings into an abstract syntax tree of expression nodes.
"""
import dataclasses
import enum
import datetime
from typing import Any
import re

import query_engine as qe


# ============================================================
# LEXER
# ============================================================
@enum.unique
class TOKEN_KIND(enum.Enum):
    """same type two operand expressions"""
    INVALID = 0
    OP2 = enum.auto()
    OP1 = enum.auto()
    #
    COMMA = enum.auto()
    PAREN_OPEN = enum.auto()
    PAREN_CLOSED = enum.auto()
    #
    STRING = enum.auto()
    NUMBER = enum.auto()
    DATE_OR_DURATION = enum.auto()
    ID = enum.auto()
    CONST = enum.auto()
    #
    EOS = enum.auto()


_ONE_CHAR_TOKEN_MISC = {
    "~": TOKEN_KIND.OP1,
    "(": TOKEN_KIND.PAREN_OPEN,
    ")": TOKEN_KIND.PAREN_CLOSED,
    ",": TOKEN_KIND.COMMA,
}


_STRING_TERMINATORS = set([' ', '\t', '(', ')', ',', '{', '}'])


_INFIX_TABLE = {
    "+": (10, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.ADD, x, y)),
    "-": (10, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.SUB, x, y)),
    "*": (11, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.MUL, x, y)),
    "/": (11, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.DIV, x, y)),
    "%": (11, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.MOD, x, y)),
    #
    "MIN": (10, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.MIN, x, y)),
    "MAX": (10, lambda x, y: qe.ExprBin(qe.EXPR_BIN_KIND.MAX, x, y)),
    #
    "IS": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, x, y, False, False)),
    "IS:d": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, x, y, False, True)),
    "IS:c": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, x, y, True, False)),
    "IS:e": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.IS, x, y, True, True)),
    #
    "CONTAINS": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, x, y, False, False)),
    "CONTAINS:d": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, x, y, False, True)),
    "CONTAINS:c": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, x, y, True, False)),
    "CONTAINS:e": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.CONTAINS, x, y, True, True)),
    #
    "REGEX": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.REGEX, x, y, False, False)),
    "REGEX:d": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.REGEX, x, y, False, True)),
    "REGEX:c": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.REGEX, x, y, True, False)),
    "REGEX:e": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, x, y, True, True)),
    #
    "GLOB": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, x, y, False, False)),
    "GLOB:d": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, x, y, False, True)),
    "GLOB:c": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, x, y, True, False)),
    "GLOB:e": (5, lambda x, y: qe.ExprMatch(qe.EXPR_MATCH_KIND.GLOB, x, y, True, True)),

    #
    "&": (4, lambda x, y:  qe.ExprAnd([x, y])),
    "|":  (3, lambda x, y: qe.ExprOr([x, y])),
    "==": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.EQ, x, y)),
    "!=": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.NE, x, y)),
    ">": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.GT, x, y)),
    "<": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.LT, x, y)),
    ">=": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.GE, x, y)),
    "<=": (5, lambda x, y: qe.ExprCmp(qe.EXPR_CMP_KIND.LE, x, y)),
}

_CONSTANTS = {
    "TRUE": lambda: qe.ValBool(True),
    "FALSE": lambda: qe.ValBool(False),
    "UNDEF": lambda: qe.ValUndef()
}

_UNARY_TABLE = {
    "~": (1, qe.ExprNot),
}


_VALUE_TAGS = {
    "$": TOKEN_KIND.ID,
    "#": TOKEN_KIND.NUMBER,
    "@": TOKEN_KIND.DATE_OR_DURATION,
}

_OP2_TOKENS = set(["+", "-", "*", "/", "%", "&", "|",
                  "<", ">", "==", "!=", "<=", ">="])


def GetOp2Token(op: str, pos: int):
    if op in _OP2_TOKENS:
        return Token(TOKEN_KIND.OP2, op, pos)
    op = op[0]
    if op in _OP2_TOKENS:
        return Token(TOKEN_KIND.OP2, op, pos)
    return None


@dataclasses.dataclass()
class Token:
    """Represents a token in the query string"""
    kind: TOKEN_KIND
    value: str
    pos: int

    def __repr__(self):
        return f"Token({self.kind}, {self.value!r}, {self.pos})"


def _skip_whitespace(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def _read_value_string(pos: int, text: str) -> str:
    start = pos
    pos += 1
    while pos < len(text):
        ch = text[pos]
        if ch in _STRING_TERMINATORS:
            break
        pos += 1
    return text[start:pos]


def _read_quoted_string(pos, text) -> str:
    start = pos
    pos += 1
    while pos < len(text):
        ch = text[pos]
        pos += 1
        if ch == '"':
            if pos < len(text) and text[pos] == '"':
                pos += 1
                continue
            return text[start:pos]
    raise ValueError(f"unterminated string at {text[start:]}")


def Tokenize(text: str):
    pos = 0
    while pos < len(text):
        pos = _skip_whitespace(text, pos)
        if pos >= len(text):
            break

        ch = text[pos]
        kind = _ONE_CHAR_TOKEN_MISC.get(ch)
        if kind is not None:
            yield Token(kind, ch, pos)
            pos += 1
            continue

        token = GetOp2Token(text[pos:pos+2], pos)
        if token:
            yield token
            pos += len(token.value)
            continue

        kind = _VALUE_TAGS.get(ch)
        if kind is not None:
            t = _read_value_string(pos, text)
            yield Token(kind, t, pos)
            pos += len(t)
            continue
        if ch == '"':
            t = _read_quoted_string(pos, text)
            yield Token(TOKEN_KIND.STRING, t, pos)
            pos += len(t)
        else:
            t = _read_value_string(pos, text)
            if t in _INFIX_TABLE:
                yield Token(TOKEN_KIND.OP2, t, pos)
            elif t in _CONSTANTS:
                yield Token(TOKEN_KIND.CONST, t, pos)
            else:
                yield Token(TOKEN_KIND.STRING, t, pos)
            pos += len(t)
    yield Token(TOKEN_KIND.EOS, "", len(text))


# ============================================================
# PARSER
# ============================================================
_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y-%m",
    "%Y",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%dT%H:%M:%S",
]

_DURATION_FMT = r'^((?P<dval>\d+)d)?((?P<hval>\d+)h)?((?P<mval>\d+)m)?((?P<sval>\d+)s)?$'


def _parse_date_or_duration(s: str) -> Any:
    for fmt in _DATE_FORMATS:
        try:
            return qe.ValDate(datetime.datetime.strptime(s, fmt))
        except ValueError:
            continue
    match = re.match(_DURATION_FMT, s)
    if match:
        d = match.group("dval")
        d = 0 if s is None else int(d)
        h = match.group("hval")
        h = 0 if h is None else int(h)
        m = match.group("mval")
        m = 0 if m is None else int(m)
        s = match.group("sval")
        s = 0 if s is None else int(s)
        return qe.ValDuration(datetime.timedelta(days=d, hours=h, minutes=m, seconds=s))

    raise ValueError(f"Bad date/duration format: {repr(s)}")


class Parser:
    """Pratt parser for building expression trees"""

    def __init__(self, tokens: list[Token]):
        assert tokens
        self.tokens = tokens
        self.pos = 0
        self.current_token = tokens[0]

    def _advance(self):
        """Move to the next token"""
        self.pos += 1
        self.current_token = self.tokens[self.pos]

    def _parse_prefix(self, token: Token) -> Any:
        """Parse prefix expressions (values, unary operators, parentheses)"""
        if token.kind == TOKEN_KIND.NUMBER:
            s = token.value[1:]
            value = float(s) if '.' in s else int(s)
            return qe.ValNumber(value)
        elif token.kind == TOKEN_KIND.CONST:
            return _CONSTANTS[token.value]()
        elif token.kind == TOKEN_KIND.STRING:
            if self.tokens[self.pos].kind == TOKEN_KIND.PAREN_OPEN:
                return self._parse_function_call(token.value)
            if token.value.startswith('"'):
                token.value = token.value[1:-1]  # Remove surrounding quotes
            return qe.ValString(token.value)

        elif token.kind == TOKEN_KIND.ID:
            return qe.Id(token.value)

        elif token.kind == TOKEN_KIND.DATE_OR_DURATION:
            # Use helper to disambiguate - for now, try to parse as both
            return _parse_date_or_duration(token.value[1:])

        elif token.kind == TOKEN_KIND.PAREN_OPEN:
            expr = self._parse_expression(0)
            if self.current_token.kind != TOKEN_KIND.PAREN_CLOSED:
                raise SyntaxError(f"Expected ')', got {self.current_token}")
            self._advance()
            return qe.ExprParen(expr)

        elif token.kind == TOKEN_KIND.OP1:
            # Unary operator
            bp, ctor = _UNARY_TABLE[token.value]
            e = self._parse_expression(bp)
            return ctor(e)
        else:
            raise SyntaxError(f"Unexpected token in prefix position: {token}")

    def _parse_function_call(self, func_name: str) -> Any:
        """Parse a function call"""

        self._advance()
        params = []
        if self.tokens[self.pos].kind != TOKEN_KIND.PAREN_CLOSED:
            while True:
                e = self._parse_expression(0)
                params.append(e)
                sep = self.tokens[self.pos]
                self._advance()
                if sep.kind == TOKEN_KIND.PAREN_CLOSED:
                    break
                assert sep.kind == TOKEN_KIND.COMMA
        return qe.ExprCall(func_name, params)

    def _parse_infix(self, left: Any, token: Token) -> Any:
        """Parse infix expressions (binary operators)"""
        assert token.kind == TOKEN_KIND.OP2, "expected op2 token"
        bp, ctor = _INFIX_TABLE[token.value]

        right = self._parse_expression(bp)
        return ctor(left, right)

    def _parse_expression(self, min_bp: int) -> Any:
        """Parse an expression with operator precedence"""
        token = self.current_token
        self._advance()
        left = self._parse_prefix(token)

        while True:
            token = self.current_token
            if token.kind in (TOKEN_KIND.EOS, TOKEN_KIND.PAREN_CLOSED, TOKEN_KIND.COMMA):
                break
            bp, _ = _INFIX_TABLE[token.value]
            if min_bp >= bp:
                break
            self._advance()
            left = self._parse_infix(left, token)
        return left

    def parse(self) -> Any:
        """Parse the token stream and return an expression tree"""
        expr = self._parse_expression(0)
        if self.current_token.kind != TOKEN_KIND.EOS:
            raise SyntaxError(f"Unexpected token: {self.current_token}")
        return expr


if __name__ == "__main__":
    import sys
    import logging

    logging.basicConfig(level=logging.INFO)
    for q in sys.stdin:
        q = q.strip()
        print("")
        print(q)
        tokens = list(Tokenize(q))
        for t in tokens:
            print(t)
        e = Parser(tokens).parse()
        print(e)
