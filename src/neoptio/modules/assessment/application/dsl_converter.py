"""Recursive-descent parser for the v1.1.0 algorithm DSL.

The grammar absorbs every pre-v1.1.0 form (``fact()`` / ``groups().response()``)
as well as the new arithmetic primitives. Everything compiles to a single
``expr`` AST leaf that the evaluator dispatches against the runtime
``scores`` / ``groups`` maps.

Grammar (case-insensitive for AND/OR/NOT/True/False)::

    expression  = or_expr
    or_expr     = and_expr ('OR' and_expr)*
    and_expr    = not_expr ('AND' not_expr)*
    not_expr    = 'NOT' not_expr | atom
    atom        = '(' expression ')' | predicate
    predicate   = scalar_expr cmp_op rhs
    rhs         = INT | 'BETWEEN' INT 'AND' INT
    cmp_op      = '>=' | '<=' | '==' | '<' | '>' | 'BETWEEN' (handled in rhs)

    scalar_expr = score_call
                | sum_call
                | sum_group_call
                | wsum_call
                | count_call
                | count_group_call
                | count_of_call
                | legacy_groups_call_count        -- groups('Y').response(True)
                | legacy_fact_truthy              -- fact('X')

    score_call          = 'score'  '(' STRING ')'
    sum_call            = 'sum'    '(' score_call (',' score_call)* ')'
    sum_group_call      = 'sum_group'   '(' STRING ')'
    wsum_call           = 'wsum'   '(' '{' STRING ':' INT (',' STRING ':' INT)* '}' ')'
    count_call          = 'count'  '(' predicate (',' predicate)* ')'
    count_group_call    = 'count_group' '(' STRING ')'
    count_of_call       = 'count_of' '(' predicate (',' predicate)* ')'

Legacy aliases the parser accepts and rewrites in place::

    fact('X') == True   ->   score('X') >= 1
    fact('X') == False  ->   score('X') == 0
    groups('Y').response(True) >= N   ->   count_group('Y') >= N
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


class DSLParseError(Exception):
    """Raised when a DSL string cannot be parsed."""

    def __init__(self, message: str, position: int = -1, raw: str = "") -> None:
        self.position = position
        self.raw = raw
        super().__init__(message)


# ── Tokens ──────────────────────────────────────────────────────────────────

_TOKEN_PATTERNS: list[tuple[str, str]] = [
    ("LPAREN", r"\("),
    ("RPAREN", r"\)"),
    ("LBRACE", r"\{"),
    ("RBRACE", r"\}"),
    ("COMMA", r","),
    ("COLON", r":"),
    ("AND", r"\band\b"),
    ("OR", r"\bor\b"),
    ("NOT", r"\bnot\b"),
    ("BETWEEN", r"\bbetween\b"),
    ("EQ", r"=="),
    ("GTE", r">="),
    ("LTE", r"<="),
    ("GT", r">"),
    ("LT", r"<"),
    # Multi-character keywords first so prefixes don't shadow them
    ("COUNT_GROUP", r"\bcount_group\b"),
    ("COUNT_OF", r"\bcount_of\b"),
    ("COUNT", r"\bcount\b"),
    ("SUM_GROUP", r"\bsum_group\b"),
    ("SUM", r"\bsum\b"),
    ("WSUM", r"\bwsum\b"),
    ("SCORE", r"\bscore\b"),
    ("RESPONSE", r"\.response"),
    ("GROUPS", r"\bgroups\b"),
    ("FACT", r"\bfact\b"),
    ("TRUE", r"\btrue\b"),
    ("FALSE", r"\bfalse\b"),
    ("STRING", r"'[^']*'"),
    ("INT", r"-?\d+"),
    ("SKIP", r"[\s]+"),
]

_MASTER_RE = re.compile(
    "|".join(f"(?P<{name}>{pat})" for name, pat in _TOKEN_PATTERNS),
    re.IGNORECASE,
)


@dataclass
class Token:
    type: str
    value: str
    pos: int


def _tokenize(dsl: str) -> list[Token]:
    tokens: list[Token] = []
    last_end = 0
    for m in _MASTER_RE.finditer(dsl):
        if m.start() != last_end:
            stray = dsl[last_end : m.start()]
            raise DSLParseError(
                f"Unexpected character(s) {stray!r} at position {last_end}",
                position=last_end,
                raw=dsl,
            )
        last_end = m.end()
        kind = m.lastgroup
        assert kind is not None
        if kind == "SKIP":
            continue
        tokens.append(Token(type=kind, value=m.group(), pos=m.start()))

    if last_end != len(dsl):
        raise DSLParseError(
            f"Unexpected trailing characters at position {last_end}",
            position=last_end,
            raw=dsl,
        )
    if not tokens:
        raise DSLParseError("Empty or unparseable DSL string", raw=dsl)
    return tokens


# ── Parser ──────────────────────────────────────────────────────────────────


@dataclass
class _Parser:
    tokens: list[Token]
    pos: int = 0
    raw: str = ""

    def _peek(self, offset: int = 0) -> Token | None:
        i = self.pos + offset
        return self.tokens[i] if 0 <= i < len(self.tokens) else None

    def _advance(self) -> Token:
        t = self.tokens[self.pos]
        self.pos += 1
        return t

    def _expect(self, *types: str) -> Token:
        t = self._peek()
        if t is None or t.type not in types:
            expected = "/".join(types)
            got = t.type if t else "EOF"
            pos = t.pos if t else len(self.raw)
            raise DSLParseError(
                f"Expected {expected}, got {got} at position {pos}",
                position=pos,
                raw=self.raw,
            )
        return self._advance()

    # — top-level —

    def parse(self) -> dict[str, Any]:
        result = self._or_expr()
        if self.pos < len(self.tokens):
            t = self.tokens[self.pos]
            raise DSLParseError(
                f"Unexpected token '{t.value}' at position {t.pos}",
                position=t.pos,
                raw=self.raw,
            )
        return result

    def _or_expr(self) -> dict[str, Any]:
        left = self._and_expr()
        operands = [left]
        while True:
            t = self._peek()
            if t is None or t.type != "OR":
                break
            self._advance()
            operands.append(self._and_expr())
        if len(operands) == 1:
            return operands[0]
        return {"op": "OR", "conditions": operands}

    def _and_expr(self) -> dict[str, Any]:
        left = self._not_expr()
        operands = [left]
        while True:
            t = self._peek()
            if t is None or t.type != "AND":
                break
            self._advance()
            operands.append(self._not_expr())
        if len(operands) == 1:
            return operands[0]
        return {"op": "AND", "conditions": operands}

    def _not_expr(self) -> dict[str, Any]:
        t = self._peek()
        if t is not None and t.type == "NOT":
            self._advance()
            return {"op": "NOT", "conditions": [self._not_expr()]}
        return self._atom()

    def _atom(self) -> dict[str, Any]:
        t = self._peek()
        if t is None:
            raise DSLParseError("Unexpected end of expression", raw=self.raw)
        if t.type == "LPAREN":
            self._advance()
            inner = self._or_expr()
            self._expect("RPAREN")
            return inner
        return self._predicate()

    # — predicates —

    def _predicate(self) -> dict[str, Any]:
        """A predicate is either a comparison (scalar cmp rhs) or a legacy
        boolean ``fact(...)`` form that we expand into ``score(...) >= 1``.
        """
        t = self._peek()
        if t is None:
            raise DSLParseError("Expected predicate, got EOF", raw=self.raw)

        if t.type == "FACT":
            return self._legacy_fact()

        scalar = self._scalar_expr()
        cmp_op, threshold = self._cmp_rhs()
        return {**scalar, "type": "expr", "cmp": cmp_op, "value": threshold}

    def _cmp_rhs(self) -> tuple[str, Any]:
        t = self._expect("GTE", "LTE", "EQ", "GT", "LT", "BETWEEN")
        if t.type == "BETWEEN":
            lo = self._expect("INT").value
            self._expect("AND")
            hi = self._expect("INT").value
            return "between", [int(lo), int(hi)]
        cmp_map = {
            "GTE": "gte",
            "LTE": "lte",
            "EQ": "eq",
            "GT": "gt",
            "LT": "lt",
        }
        rhs = self._expect("INT").value
        return cmp_map[t.type], int(rhs)

    # — scalar producers —

    def _scalar_expr(self) -> dict[str, Any]:
        t = self._peek()
        if t is None:
            raise DSLParseError("Expected scalar expression, got EOF", raw=self.raw)
        if t.type == "SCORE":
            return self._score_call()
        if t.type == "SUM":
            return self._sum_call()
        if t.type == "SUM_GROUP":
            return self._sum_group_call()
        if t.type == "WSUM":
            return self._wsum_call()
        if t.type == "COUNT":
            return self._count_call()
        if t.type == "COUNT_GROUP":
            return self._count_group_call()
        if t.type == "COUNT_OF":
            return self._count_of_call()
        if t.type == "GROUPS":
            return self._legacy_group_count()
        raise DSLParseError(
            f"Unexpected token '{t.value}' at position {t.pos}",
            position=t.pos,
            raw=self.raw,
        )

    def _score_call(self) -> dict[str, Any]:
        self._expect("SCORE")
        self._expect("LPAREN")
        fid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        return {"op": "score", "fact_id": fid}

    def _sum_call(self) -> dict[str, Any]:
        self._expect("SUM")
        self._expect("LPAREN")
        ids: list[str] = []
        ids.append(self._read_score_arg())
        while self._peek() and self._peek().type == "COMMA":  # type: ignore[union-attr]
            self._advance()
            ids.append(self._read_score_arg())
        self._expect("RPAREN")
        return {"op": "sum", "facts": ids}

    def _read_score_arg(self) -> str:
        """Inside a sum(...) every argument must be a bare score('X')."""
        self._expect("SCORE")
        self._expect("LPAREN")
        fid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        return fid

    def _sum_group_call(self) -> dict[str, Any]:
        self._expect("SUM_GROUP")
        self._expect("LPAREN")
        gid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        return {"op": "sum_group", "group_id": gid}

    def _wsum_call(self) -> dict[str, Any]:
        self._expect("WSUM")
        self._expect("LPAREN")
        self._expect("LBRACE")
        weights: dict[str, int] = {}
        weights.update(self._read_weight_pair())
        while self._peek() and self._peek().type == "COMMA":  # type: ignore[union-attr]
            self._advance()
            weights.update(self._read_weight_pair())
        self._expect("RBRACE")
        self._expect("RPAREN")
        return {"op": "wsum", "weights": weights}

    def _read_weight_pair(self) -> dict[str, int]:
        fid = self._expect("STRING").value.strip("'")
        self._expect("COLON")
        # Allow signed ints for weights
        n = int(self._expect("INT").value)
        return {fid: n}

    def _count_call(self) -> dict[str, Any]:
        self._expect("COUNT")
        return self._count_predicates(op="count")

    def _count_of_call(self) -> dict[str, Any]:
        self._expect("COUNT_OF")
        return self._count_predicates(op="count_of")

    def _count_predicates(self, *, op: str) -> dict[str, Any]:
        self._expect("LPAREN")
        preds: list[dict[str, Any]] = [self._predicate()]
        while self._peek() and self._peek().type == "COMMA":  # type: ignore[union-attr]
            self._advance()
            preds.append(self._predicate())
        self._expect("RPAREN")
        return {"op": op, "predicates": preds}

    def _count_group_call(self) -> dict[str, Any]:
        self._expect("COUNT_GROUP")
        self._expect("LPAREN")
        gid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        return {"op": "count_group", "group_id": gid}

    # — legacy aliases (auto-translated, preserved for forward-compat) —

    def _legacy_fact(self) -> dict[str, Any]:
        """``fact('X') == True`` -> ``score('X') >= 1``;
        ``fact('X') == False`` -> ``score('X') == 0``."""
        self._expect("FACT")
        self._expect("LPAREN")
        fid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        self._expect("EQ")
        b = self._expect("TRUE", "FALSE")
        if b.type == "TRUE":
            return {
                "type": "expr",
                "op": "score",
                "fact_id": fid,
                "cmp": "gte",
                "value": 1,
            }
        return {
            "type": "expr",
            "op": "score",
            "fact_id": fid,
            "cmp": "eq",
            "value": 0,
        }

    def _legacy_group_count(self) -> dict[str, Any]:
        """``groups('Y').response(True)`` -> ``count_group('Y')`` (scalar).

        The caller is ``_predicate`` which then attaches the comparator/RHS,
        producing a complete ``count_group >= N`` expr leaf.
        """
        self._expect("GROUPS")
        self._expect("LPAREN")
        gid = self._expect("STRING").value.strip("'")
        self._expect("RPAREN")
        self._expect("RESPONSE")
        self._expect("LPAREN")
        b = self._expect("TRUE", "FALSE")
        self._expect("RPAREN")
        if b.type != "TRUE":
            # response(False) >= N would translate to a "count members where
            # score == 0" semantics that no live algorithm uses. We refuse
            # rather than silently materialise a different operator.
            raise DSLParseError(
                "groups(...).response(False) is not supported in v1.1.0; "
                "please rewrite with explicit score('X') == 0 conjunctions.",
                raw=self.raw,
            )
        return {"op": "count_group", "group_id": gid}


# ── Public API ──────────────────────────────────────────────────────────────


def convert_dsl_to_ast(dsl: str) -> dict[str, Any]:
    """Convert a raw DSL algorithm string to a JSONB-compatible AST dict."""
    dsl = dsl.strip()
    if not dsl:
        raise DSLParseError("Empty DSL string", raw=dsl)

    tokens = _tokenize(dsl)
    parser = _Parser(tokens=tokens, raw=dsl)
    return parser.parse()


def extract_references(ast: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Walk an AST and collect every referenced fact_id and group_id."""
    fact_ids: set[str] = set()
    group_ids: set[str] = set()
    _walk_refs(ast, fact_ids, group_ids)
    return fact_ids, group_ids


def _walk_refs(
    node: dict[str, Any], fact_ids: set[str], group_ids: set[str]
) -> None:
    if not isinstance(node, dict):
        return

    if node.get("type") != "expr" and "op" in node:
        for cond in node.get("conditions", []):
            _walk_refs(cond, fact_ids, group_ids)
        return

    if node.get("type") == "expr":
        op = node.get("op")
        if op == "score":
            fid = node.get("fact_id")
            if isinstance(fid, str):
                fact_ids.add(fid)
        elif op == "sum":
            for fid in node.get("facts") or []:
                if isinstance(fid, str):
                    fact_ids.add(fid)
        elif op == "sum_group" or op == "count_group":
            gid = node.get("group_id")
            if isinstance(gid, str):
                group_ids.add(gid)
        elif op == "wsum":
            weights = node.get("weights") or {}
            if isinstance(weights, dict):
                for fid in weights.keys():
                    if isinstance(fid, str):
                        fact_ids.add(fid)
        elif op in ("count", "count_of"):
            for pred in node.get("predicates") or []:
                _walk_refs(pred, fact_ids, group_ids)
