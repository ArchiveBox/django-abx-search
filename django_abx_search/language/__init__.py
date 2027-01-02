import json
import re
from dataclasses import dataclass, field
from functools import lru_cache

from django.db import connection
from django.db.models import BinaryField, BooleanField, Case, Func, Q, TextField, Value, When
from django.db.models.functions import Cast, Coalesce, Left, Length, Lower, Right, StrIndex
from django.db.models.lookups import EndsWith, Exact, GreaterThan, IRegex, StartsWith


@dataclass(frozen=True)
class Term:
    """One search condition. For `author:"Jane Austen"`, `field` is `author` and `value` is
    `Jane Austen`. Plain text uses the field `word` and a quoted phrase uses `literal`.
    For list fields, iterate `term.operands()` to keep quoted commas and each value’s anchors intact.
    """

    field: str
    value: str
    items: tuple = ()
    lookups: tuple[str, ...] = ()
    # A forwarded query must preserve quotes around literal delimiters. They
    # don't distinguish otherwise identical conditions in the SQL planner.
    raw: str = field(default="", compare=False, repr=False)

    @property
    def lookup(self):
        return self.lookups[0] if self.lookups else ""

    def comparison(self, lookup, *, insensitive=False):
        # Keep typed comparisons and explicit regexes intact. Only a text
        # containment lookup can be narrowed by the operand's anchors.
        if not self.lookup or lookup not in {"contains", "icontains"}:
            return lookup
        if insensitive and self.lookup != "exact":
            return "i" + self.lookup
        return self.lookup

    def literal(self, *, before=r"\A", after=r"\Z", padding=""):
        # Callers matching part of a larger string (such as an extension)
        # supply the allowed text on either side of the escaped operand.
        left = before if self.lookup in {"startswith", "exact"} else padding
        right = after if self.lookup in {"endswith", "exact"} else padding
        return left + re.escape(self.value) + right

    def operands(self):
        for index, part in enumerate(self.items or self.value.split(",")):
            lookup = self.lookups[index] if self.lookups else ""
            yield Term(self.field, part, lookups=(lookup,) if lookup else ())


@dataclass(frozen=True)
class Expr:
    """A group of search conditions. For `author:Wells OR author:Twain`, `op` is `"or"` and
    `args` contains two terms. Groups can nest, so `~(author:Wells OR author:Twain)` wraps
    that group in a `"not"` expression. A space between conditions means `"and"`.
    """

    op: str
    args: tuple


# Scan at the current offset. In particular, an unclosed literal must fail
# there instead of restarting a search at each escaped quote inside it.
TOKEN = re.compile(r'\s+|[()~]|[^\s()~"]+')
JSON_STRING = json.JSONDecoder()


def parse(source, *, django=False, operators=(), aliases=None, list_fields=(), text_field=None):
    """Turn a search string into one `Term` or a tree of `Expr` groups. Pass the field names
    supported by the view in `operators`. An alias lets readers use a shorter name for a field.

    ```python
    from django_abx_search.language import parse

    term = parse('by:"Jane Austen"', operators={"author"}, aliases={"by": "author"})
    assert (term.field, term.value) == ("author", "Jane Austen")

    languages = parse("language:en,fr", operators={"language"}, list_fields={"language"})
    assert [item.value for item in languages.operands()] == ["en", "fr"]
    ```

    An unquoted `^` at the start of a value selects `startswith`, a trailing `$` selects
    `endswith`, and both together select `exact`. Pass the term to `substring()` to apply
    these comparisons. For example, `title:^"The Adventures"` matches titles starting with that phrase.

    Handle a blank search before calling `parse()`. Empty or malformed queries raise `ValueError`.
    Django lookup paths such as `title__icontains` can parse even when absent from `operators`.
    Check the permitted fields and comparisons before building a database filter.
    """
    if len(source) > 4096:
        raise ValueError("Query exceeds 4096 characters")
    tokens = []
    end = 0
    while end < len(source):
        start = end
        if source[start] == '"':
            try:
                _, end = JSON_STRING.raw_decode(source, start)
            except ValueError as error:
                raise ValueError(f"Invalid quoted text at {start}") from error
        else:
            match = TOKEN.match(source, start)
            if match is None:
                raise ValueError(f"Invalid token at {start}")
            end = match.end()
        token = source[start:end]
        if not token.isspace():
            tokens.append((token, start, end))
    if not tokens or len(tokens) > 128:
        raise ValueError("Empty, incomplete, or overlong query")
    i = 0

    def peek():
        return tokens[i][0] if i < len(tokens) else None

    def primary():
        nonlocal i
        word = peek()
        if word in (None, ")", "AND", "OR"):
            raise ValueError("Expected a search term")
        i += 1
        if word == "~":
            return Expr("not", (primary(),))
        if word == "(":
            node = disjunction()
            if peek() != ")":
                raise ValueError("Expected closing parenthesis")
            i += 1
            return node
        if word.startswith('"'):
            return Term("literal", json.loads(word))
        field, sep, value = word.partition(":")
        # Accept Django lookup notation pasted from a filter. Keep plain
        # key=value text and URL query parameters as ordinary search terms.
        if not django and re.match(r"^[a-z][a-z0-9_.]*__[a-z_]+=", word, re.IGNORECASE):
            field, sep, value = word.partition("=")
        if not sep or word.lower().startswith(("https://", "http://")):
            return Term("word", word)
        # Django resolves model paths itself. Preserve case for JSON keys
        # and avoid applying aliases to other models.
        if not django:
            field = field.lower()
            if aliases:
                field = aliases.get(field) or field
            if field != text_field and field not in operators and not re.fullmatch(r"[a-z][a-z0-9_.]*__[a-z_]+", field):
                raise ValueError(f"Unknown field {field}")
        # Keep the undecoded edges until after splitting on unquoted commas.
        # Adjacent quoted and unquoted text belongs to the same operand.
        start = tokens[i - 1][2] - len(value)
        listed = not django and field in list_fields
        pieces = [value]
        while i < len(tokens) and tokens[i][1] == tokens[i - 1][2] and peek() not in ("(", ")", "~"):
            pieces.append(peek())
            i += 1
        raw = source[start : tokens[i - 1][2]]
        if listed:
            parts = [[]]
            for piece in pieces:
                if piece.startswith('"'):
                    parts[-1].append(piece)
                    continue
                first, *more = piece.split(",")
                parts[-1].append(first)
                parts.extend([item] for item in more)
            if len(parts) > 100:
                raise ValueError(f"Use between 1 and 100 nonempty values for {field}")
        else:
            parts = [pieces]
        values, lookups = [], []
        for pieces in parts:
            # An explicit regex owns its syntax, including both anchors.
            anchors = not field.endswith(("__regex", "__iregex"))
            prefix = anchors and pieces[0].startswith("^")
            suffix = anchors and pieces[-1].endswith("$")
            if prefix:
                pieces[0] = pieces[0][1:]
            if suffix:
                pieces[-1] = pieces[-1][:-1]
            part = "".join(json.loads(piece) if piece.startswith('"') else piece for piece in pieces)
            if not part:
                raise ValueError(f"Empty {field}")
            values.append(part)
            lookups.append("exact" if prefix and suffix else "startswith" if prefix else "endswith" if suffix else "")
        if not django and field == text_field:
            field = "literal" if '"' in raw else "word"
        items = tuple(values) if listed and any("," in part for part in values) else ()
        return Term(field, ",".join(values), items, tuple(lookups) if any(lookups) else (), raw)

    def conjunction():
        nonlocal i
        terms = [primary()]
        while peek() not in (None, ")", "OR"):
            if peek() == "AND":
                i += 1
            terms.append(primary())
        return terms[0] if len(terms) == 1 else Expr("and", tuple(terms))

    def disjunction():
        nonlocal i
        terms = [conjunction()]
        while peek() == "OR":
            i += 1
            terms.append(conjunction())
        return terms[0] if len(terms) == 1 else Expr("or", tuple(terms))

    tree = disjunction()
    if peek() is not None or any(not t.value for t in leaves(tree)):
        raise ValueError("Unexpected token or empty literal")
    if any("\x00" in term.value or re.search(r"[\ud800-\udfff]", term.value) for term in leaves(tree)):
        raise ValueError("Search values must contain valid text")
    return tree


def leaves(node):
    """Walk a parsed query when your view needs to resolve each condition separately. The iterator yields
    terms in input order, including excluded terms.
    """
    if isinstance(node, bool):
        return
    if isinstance(node, Term):
        yield node
    else:
        for arg in node.args:
            yield from leaves(arg)


def simplify(node, values):
    """After checking some conditions, pass their terms and boolean results as a mapping. The result is a
    smaller query or a boolean if the answer is already known.
    """
    if isinstance(node, Term):
        return values.get(node, node)
    if isinstance(node, bool):
        return node
    args = [simplify(arg, values) for arg in node.args]
    if node.op == "not":
        child = args[0]
        if isinstance(child, bool):
            return not child
        if isinstance(child, Expr):
            if child.op == "not":
                return child.args[0]
            # Push NOT through groups without distributing AND over OR. This
            # exposes contradictory operands while keeping tree size linear.
            return simplify(Expr("or" if child.op == "and" else "and", tuple(Expr("not", (arg,)) for arg in child.args)), {})
        return Expr("not", (child,))
    decisive = node.op == "or"
    args = [part for arg in args for part in (arg.args if isinstance(arg, Expr) and arg.op == node.op else (arg,))]
    # A sibling must be true in AND (false in OR) for another branch to matter.
    # Substitute only these logical requirements, never an index omission.
    facts = {}
    for arg in args:
        term = arg if isinstance(arg, Term) else arg.args[0] if isinstance(arg, Expr) and arg.op == "not" else None
        if isinstance(term, Term):
            value = not decisive if isinstance(arg, Term) else decisive
            if term in facts and facts[term] != value:
                return decisive
            facts[term] = value
    if facts:
        args = [simplify(arg, facts) if isinstance(arg, Expr) and arg.op != "not" else arg for arg in args]
    if decisive in args:
        return decisive
    remaining = tuple(dict.fromkeys(a for a in args if not isinstance(a, bool)))
    if not remaining:
        return not decisive
    return remaining[0] if len(remaining) == 1 else Expr(node.op, remaining)


def has_uppercase(value):
    """Return whether a search value contains an uppercase letter. For `title:world` the
    value is `world`, so `substring()` can also find `World`.
    """
    # Each operator decides from its decoded value. Field names, Boolean
    # keywords and neighboring operands never affect the decision.
    return any(char.isupper() for char in value)


@lru_cache(maxsize=128)
def literal_pattern(value):
    """Compile a regular expression that matches the text literally. Uppercase letters make the match case-sensitive."""
    term = value if isinstance(value, Term) else Term("literal", value)
    return re.compile(term.literal(), 0 if term.lookup or has_uppercase(term.value) else re.IGNORECASE)


def json_substring_guard(column, params, needles, *, match_case, keys_only=False):
    # A string/boolean match needs these letters in the serialized JSON too,
    # unless an ASCII letter was escaped. Four letters exclude SQLite's numeric
    # renderings (including Inf). For case-insensitive matches, avoid I/K/S:
    # Python also folds dotted/dotless I, Kelvin sign and long S to those letters.
    # Other Unicode text cannot produce this anchor and need not trigger parsing.
    letters = "abcdefghijklmnopqrstuvwxyz" if match_case else "abcdefghjlmnopqrtuvwxyz"
    anchors = []
    unicode_case = False
    for needle in needles:
        # Object keys are always strings. A three-letter extension can
        # reject a whole manifest before json_each visits any paths.
        anchor = max(re.findall(f"[{letters}{letters.upper()}]+", needle), key=len, default="")
        if len(anchor) < (3 if keys_only else 4):
            # Keep the existing broad prefilter for words without a safe run
            # (e.g. coding). Such runs may also come from Unicode case folding.
            anchor = max(re.findall(r"[A-Za-z]{4,}", needle), key=len, default="")
            unicode_case |= bool(anchor)
        anchors.append(anchor)
    if not anchors or not all(anchors):
        return None
    clauses = [f"typeof({column}) != 'text'"]
    values = [*params]
    for anchor in dict.fromkeys(anchors):
        clauses.append(f"{column} LIKE %s")
        values.extend((*params, f"%{anchor}%"))
    clauses.append(f"{column} GLOB %s")
    values.extend((*params, r"*\u*" if unicode_case else r"*\u00[4-7][0-9A-Fa-f]*"))
    if unicode_case:
        clauses.append(f"length({column}) != length(CAST({column} AS BLOB))")
        values.extend((*params, *params))
    return f"({' OR '.join(clauses)})", tuple(values)


class ConfigContains(Func):
    """Match a literal or parsed `Term` against scalar values throughout a JSON field. For example,
    `Q(ConfigContains("config", term))` searches nested values without requiring a fixed JSON path.
    """

    arity = 2
    # Recursive scalar traversal cannot use an ordinary fixed-path lookup.
    # Costs are (JSON iterations, related queries, additional expression work).
    sql_cost = (1, 0, 0)

    def __init__(self, field, term):
        if isinstance(term, str):
            term = Term("literal", term)
        self.needle = term.value
        self.match_case = bool(term.lookup) or has_uppercase(term.value)
        super().__init__(field, Value(literal_pattern(term).pattern), output_field=BooleanField())

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context):
        # Let Django qualify the column and bind the needle even inside a joined
        # or aliased subquery. Only the set-returning JSON primitive is vendor SQL.
        column, lhs_params = compiler.compile(self.source_expressions[0])
        value, rhs_params = compiler.compile(self.source_expressions[1])
        if connection.vendor == "postgresql":
            operator = "~" if self.match_case else "~*"
            sql = f"""SELECT 1 FROM jsonb_path_query({column}, 'strict $.**') AS j(val)
                      WHERE jsonb_typeof(j.val) IN ('string','number','boolean')
                        AND (j.val #>> '{{}}') {operator} {value}"""
        else:
            prefix = "" if self.match_case else "(?i)"
            sql = f"""SELECT 1 FROM json_tree({column}) j WHERE j.type NOT IN ('null','array','object')
                      AND (CASE j.type WHEN 'true' THEN 'true' WHEN 'false' THEN 'false'
                                ELSE CAST(j.atom AS TEXT) END) REGEXP ('{prefix}' || {value})"""
            if guard := json_substring_guard(column, lhs_params, (self.needle,), match_case=self.match_case):
                # The serialized text is only a necessary condition. Keys and
                # text spanning scalar boundaries must never prove a value hit.
                # Django compares this boolean expression to TRUE. Older
                # SQLite eagerly evaluates scalar AND, so require a lazy branch.
                return f"(CASE WHEN {guard[0]} THEN EXISTS ({sql}) ELSE 0 END)", (*guard[1], *lhs_params, *rhs_params)
        return f"EXISTS ({sql})", (*lhs_params, *rhs_params)


class InsensitiveLiteral(Func):
    def __init__(self, *expressions, **extra):
        super().__init__(*expressions, output_field=BooleanField(), **extra)

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context):
        text, needle = self.get_source_expressions()
        return compiler.compile(IRegex(text, Value(re.escape(needle.value))))

    def as_sqlite(self, compiler, connection, **extra_context):
        text, needle = self.get_source_expressions()
        if not needle.value.isascii():
            return self.as_sql(compiler, connection)
        # SQLite's built-in lower() handles ASCII in C. Only non-ASCII
        # haystacks can need Django's Python Unicode regex after a miss.
        return compiler.compile(
            Case(
                When(GreaterThan(StrIndex(Lower(text), Value(needle.value.lower())), Value(0)), then=True),
                When(Exact(Length(text), Length(Cast(text, BinaryField()))), then=False),
                default=IRegex(text, Value(re.escape(needle.value))),
            ),
        )


def substring(field, value, *, match_case=None):
    """Build a Django `Q` condition that searches a field for literal text.
    `books.filter(substring("title", "world"))` finds both *The Lost World* and
    *The War of the Worlds*. Uppercase letters make an unanchored search case-sensitive.
    Set `match_case=True` or `False` to override that choice.

    Pass a parsed `Term` to use anchors. In a plain string, `^` and `$` match those characters literally.
    """
    lookup = ""
    if isinstance(value, Term):
        lookup, value = value.lookup, value.value
    if lookup:
        if isinstance(field, str):
            condition = Q(**{f"{field}__{lookup}": value})
        else:
            comparison = {"startswith": StartsWith, "endswith": EndsWith, "exact": Exact}[lookup]
            condition = Q(comparison(field, Value(value)))
        # SQLite implements both lookups with ASCII case-insensitive LIKE.
        # Keep the prefix lookup for index access and verify the matched
        # characters with equality, just as exact matches already do.
        if lookup != "exact" and connection.vendor == "sqlite":
            edge = Left if lookup == "startswith" else Right
            condition &= Q(Exact(edge(Coalesce(field, Value(""), output_field=TextField()), len(value)), Value(value)))
        return condition
    if match_case is None:
        match_case = has_uppercase(value)
    text = Coalesce(field, Value(""), output_field=TextField())
    if match_case:
        return Q(GreaterThan(StrIndex(text, Value(value)), Value(0)))
    return Q(InsensitiveLiteral(text, Value(value)))


def positive_terms(node, negated=False):
    """Yield terms that the search includes, skipping excluded terms. Use these to highlight matching text."""
    if isinstance(node, bool):
        return
    if isinstance(node, Term):
        if not negated:
            yield node
        return
    for child in node.args:
        yield from positive_terms(child, negated != (node.op == "not"))


def sql_predicate_bounds(predicate, max_cost, *, cost):
    # Keep cheap proofs of a SQL operator without evaluating its expensive branches.
    if max_cost is None or cost(predicate) <= max_cost:
        return predicate, predicate
    if not isinstance(predicate, Q) or predicate.connector not in {Q.AND, Q.OR}:
        return False, True
    bounds = [sql_predicate_bounds(child, max_cost, cost=cost) for child in predicate.children]

    def combine(parts):
        decisive = predicate.connector == Q.OR
        if any(part is decisive for part in parts):
            return decisive
        known = [part for part in parts if not isinstance(part, bool)]
        return Q(*known, _connector=predicate.connector) if known else not decisive

    lower, upper = (combine(parts) for parts in zip(*bounds)) if bounds else (True, True)
    # Unknown expensive work remains unknown under NOT. Negating only its
    # cheap candidate set would exclude valid results instead of delaying them.
    if predicate.negated:
        return tuple(not part if isinstance(part, bool) else ~part for part in (upper, lower))
    return lower, upper


def sql_bounds(node, sql, text=None, *, db=None, max_cost=None, cost=None, group=None):
    """Use before a slow external search to identify records the database can already confirm or rule out.

    Map terms to Django `Q` conditions in `sql`. Omit terms still waiting for results. The returned pair
    describes certain matches and possible matches. Either filter may be a boolean when all or no
    records qualify.
    """

    # A negated possible match is a certain rejection. Reverse the bounds
    # under NOT so an unverified term cannot exclude a valid result.
    if max_cost is not None and cost is None:
        raise ValueError("max_cost requires a cost function")

    def visit(node, negated=False):
        if isinstance(node, bool):
            value = node != negated
            return value, value
        if isinstance(node, Term):
            if node in sql:
                bounds = sql_predicate_bounds(sql[node], max_cost, cost=cost)
            else:
                proof = (text or {}).get(node, False)
                bounds = (sql_predicate_bounds(proof, max_cost, cost=cost)[0], True)
            return tuple(not q if isinstance(q, bool) else ~q for q in reversed(bounds)) if negated else bounds
        if node.op == "not":
            return visit(node.args[0], not negated)

        # Push negation to the leaves using De Morgan's laws. Flatten only
        # associative groups: distributing AND over OR could grow exponentially.
        disjunction = (node.op == "or") != negated
        connector = Q.OR if disjunction else Q.AND
        args = node.args
        grouped = []
        if db and group:
            # Boolean simplification can turn NOT(OR) into an AND of negated
            # leaves. Both forms can share a single posting set.
            negated_members = node.op == "and"

            def alternatives(children):
                for child in children:
                    if isinstance(child, Expr) and child.op == node.op:
                        yield from alternatives(child.args)
                    else:
                        yield child

            args = list(alternatives(args))
            members = {
                arg: arg.args[0] if negated_members else arg
                for arg in args
                if not negated_members or (isinstance(arg, Expr) and arg.op == "not")
            }
            for terms, predicate in group(members, sql, db):
                grouped.append(~predicate if negated != negated_members else predicate)
                args = [arg for arg in args if arg not in terms]

        bounds = [visit(arg, negated) for arg in args]
        bounds.extend(sql_predicate_bounds(predicate, max_cost, cost=cost) for predicate in grouped)

        def combine(column):
            if any(part is disjunction for part in column):
                return disjunction
            parts = []
            for part in column:
                if isinstance(part, Q):
                    if part.children and not part.negated and part.connector == connector:
                        parts.extend(part.children)
                    else:
                        parts.append(part)
            if not parts:
                return not disjunction
            if len(parts) == 1 and isinstance(parts[0], Q):
                return parts[0]
            # Short-circuit inexpensive proofs/rejections first, including
            # siblings that were originally inside a parenthesized group.
            if cost and len(parts) > 1:
                parts.sort(key=cost)
            return Q(*parts, _connector=connector)

        lower = combine(tuple(pair[0] for pair in bounds))
        if all(pair[0] is pair[1] for pair in bounds):
            return lower, lower
        return lower, combine(tuple(pair[1] for pair in bounds))

    return visit(node)


def external_query(query, providers):
    """Split a user's search into a provider name, a set of sources, and the remaining search text.

    Pass a mapping of provider names to field names. For `{"library": "branch"}`, the query
    `branch:central author:Austen` selects `library`, sources `{"central"}`, and `author:Austen`.
    A query without a selector keeps its original text. Ambiguous selections raise `ValueError`
    before any provider is contacted.
    """
    fields = {key: name for name, key in providers.items() if key}
    if not any(key + ":" in query.lower() for key in fields):
        return None, set(), query

    # A remote service may accept fields unknown to the local model.
    # The existing parser's unrestricted field mode keeps these operands intact.
    tree = parse(query, django=True)
    terms = tree.args if isinstance(tree, Expr) and tree.op == "and" else (tree,)
    sources, remaining = set(), []
    provider = None

    def render(node):
        if isinstance(node, Term):
            if node.field == "word":
                return node.value
            if node.field == "literal":
                return json.dumps(node.value, ensure_ascii=False)
            return f"{node.field}:{node.raw}"
        if node.op == "not":
            return "~" + render(node.args[0])
        return "(" + (" " + node.op.upper() + " ").join(map(render, node.args)) + ")"

    for term in terms:
        if not any(t.field.lower() in fields for t in leaves(term)):
            remaining.append(term)
            continue
        # A selector may narrow a whole query or combine alternative sources.
        # Never broaden an ambiguous OR or negative selector into a broadcast.
        group = term.args if isinstance(term, Expr) and term.op == "or" else (term,)
        for item in group:
            if not isinstance(item, Term) or item.field.lower() not in fields:
                raise ValueError("Choose the search source outside the expression")
            name = fields[item.field.lower()]
            if provider and name != provider:
                raise ValueError("Choose one search provider")
            provider = name
            sources.add(item.value.lower())
    return provider, sources, " ".join(map(render, remaining)) if provider else query
