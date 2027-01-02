"""Compile and stream a parsed search within a Django queryset."""

import math
from collections import defaultdict
from functools import cached_property, partial
from typing import ClassVar

from django.db import connections
from django.db.models import Case, Count, Q, Value, When

from django_abx_search.pagination.paginators import sql_predicate_cost
from django_abx_search.pagination.prefetch import PAGE_SIZE, CandidateRowPredicate, indexed_predicate
from django_abx_search.pagination.search import QuerySetSearch

from . import Expr, Term, leaves, positive_terms, simplify, sql_bounds, sql_predicate_bounds


class SQLSearch(QuerySetSearch):
    """Apply a parsed search to a Django queryset. Start with the records the current user
    can see. Supply a function that maps each allowed term to a Django `Q` condition.
    `SQLSearch` combines those conditions according to the query’s grouping and negation.

    For a queryset of books, find Jane Austen’s works excluding titles containing `Pride`.

    ```python
    from django_abx_search.language import parse, substring
    from django_abx_search.language.search import SQLSearch

    def book_filter(term):
        if term.field == "author":
            return substring("author", term)
        if term.field in {"title", "word", "literal"}:
            return substring("title", term)
        raise ValueError("Unsupported search field")

    tree = parse('author:"Jane Austen" ~title:Pride', operators={"author", "title"})
    matches = SQLSearch(books, tree, book_filter).sql_queryset()
    ```

    - `sql_queryset()` returns matching records when Django can evaluate the whole query.
    - `stream_queryset(matches)` yields matching IDs in the requested order. Set `stop_event` to cancel a search.
    - For terms that need an index, return `None` from the condition function. `confirm_postings(ids, word)`
      checks incoming IDs against the complete expression and the original queryset.
    - With `count_field="author"`, `author_count__gt:2` selects authors with more than two matching books before
      pagination.

    ![Finding books by H. G. Wells and streaming their IDs in title order](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/language/sql.png)
    """

    count_lookups = ("exact", "gt", "gte", "lt", "lte")
    ranked_fields: ClassVar[tuple[str, ...]] = ()
    priority_orderings: ClassVar[dict[str, tuple[str, ...]]] = {}

    def __init__(
        self, scope, tree, predicate, *, count_field=None, group=None, stop_event=None, streaming=False, progress=None, reader_limit=None
    ):
        super().__init__(scope, stop_event=stop_event, streaming=streaming, progress=progress, reader_limit=reader_limit)
        self._bounds = partial(sql_bounds, cost=sql_predicate_cost, group=group)
        terms = tuple(dict.fromkeys(leaves(tree)))
        counts = {t for t in terms if count_field and t.field.startswith(f"{count_field}_count__")}
        self.sql = {t: q for t in terms if t not in counts and (q := predicate(t)) is not None}
        self.uses_count = bool(counts)
        if counts:
            name = f"{count_field}_count"

            # Count the complete filtered set. An OR between a row and its
            # aggregate has no single input set, unlike (A OR B) AND count.
            def grouped(node):
                if isinstance(node, Term):
                    return False
                if node.op == "and":
                    return any(grouped(child) for child in node.args)
                return bool(counts.intersection(leaves(node))) and (node.op != "not" or isinstance(node.args[0], Expr))

            if grouped(tree):
                raise ValueError(f"Combine {name} with other filters using AND.")
            if len(self.sql) + len(counts) != len(terms):
                raise ValueError(f"Use database search fields with {name}.")
            condition = self._bounds(tree, self.sql, db=scope.db)[1]
            rows = scope if condition is True else scope.filter(condition)
            # Group in a subquery so later primary-key probes cannot change
            # the count. Multiple matching related rows count only once.
            groups = rows.order_by().values(count_field).annotate(**{name: Count("pk", distinct=True)})
            for term in counts:
                if term.field.removeprefix(f"{name}__") not in self.count_lookups or not term.value.isdecimal():
                    raise ValueError(f"Compare {name} with a nonnegative integer.")
                values = groups.filter(**{term.field: int(term.value)}).values(count_field)
                self.sql[term] = Q(**{f"{count_field}__in": values})

        # Validate all operators before eliminating dead branches. Only
        # remaining terms need index probes or external lookups.
        self.tree = simplify(tree, {})
        self.terms = tuple(dict.fromkeys(leaves(self.tree)))
        for term in self.sql.keys() - set(self.terms):
            del self.sql[term]
        self.evidence = {}
        self.indexed_evidence = {}
        for term, condition in self.sql.items():
            if condition and not condition.negated and len(condition.children) == 1:
                proof = condition.children[0]
                if isinstance(proof, CandidateRowPredicate) and proof.candidates is not None:
                    # An indexed prefix supplies candidates. The point predicate
                    # still has to verify each match in the original scope.
                    self.indexed_evidence[term] = Q(pk__in=proof.candidates[:PAGE_SIZE]) & proof.source_expressions[1]
        self.priority_ordering = self.priority_orderings.get(self.tree.field) if isinstance(self.tree, Term) else None
        self.sql_ordering = self.priority_ordering or ("pk",)
        self.hinted_ids = {}
        self.word_hits = defaultdict(set)
        self.exhausted_words = set()

    @staticmethod
    def key(pk, /):
        return pk

    @cached_property
    def indexed_bounds(self):
        self.indexed_candidates = bool(self.indexed_evidence and getattr(self.tree, "op", None) == "and")
        direct = {term: q for term, q in self.sql.items() if term not in self.indexed_evidence and indexed_predicate(self.scope.model, q)}
        quick, narrow = self._bounds(self.tree, direct, self.indexed_evidence)
        if self.indexed_evidence and (quick is False or getattr(self.tree, "op", None) == "and"):
            # A hit on any indexed operand can seed an AND. Requiring a
            # prefix hit on every term loses early matches where a sibling
            # only matches as a substring. Check the whole expression instead.
            certain, _ = self._bounds(self.tree, self.sql, self.evidence)
            hints = [self.indexed_evidence[t] for t in positive_terms(self.tree) if t in self.indexed_evidence]
            if hints and isinstance(certain, Q):
                # A combined OR can discard all the individual indexes.
                # Bound each seek before checking the remaining expression.
                candidates = [
                    Q(pk__in=self.witnesses(wave, indexed=True)[:PAGE_SIZE]) for wave in self.indexed_waves(Q(*hints, _connector=Q.OR))
                ]
                quick = Q(*candidates, _connector=Q.OR) & certain
        return quick, narrow

    @cached_property
    def complete_sql_predicate(self):
        complete = self._bounds(self.tree, self.sql, db=self.scope.db)[1]
        if sql_predicate_cost(complete)[0]:
            _, possible = self._bounds(self.tree, self.sql, db=self.scope.db, max_cost=(0, math.inf, math.inf))
            if isinstance(complete, Q) and isinstance(possible, Q) and possible != complete:
                # A cheap upper bound rejects impossible rows before any JSON
                # work, including beneath NOT where no cheap positive exists.
                # sql_bounds already sorts conjuncts by cost. Don't repeat
                # required checks (including correlated subqueries) ahead of
                # themselves. Keep OR and NOT groups intact as single checks.
                if not complete.negated and complete.connector == Q.AND:
                    checks = possible.children if not possible.negated and possible.connector == Q.AND else [possible]
                    possible = Q(*(check for check in checks if check not in complete.children))
                return possible & complete
        return complete

    @cached_property
    def sql_priorities(self):
        # Both the streamed prefix and later SQL pages must agree on the
        # first sufficient proof for each row, including Boolean queries.
        quick = self.indexed_bounds[0]
        priorities = []
        if isinstance(quick, Q) and quick and quick != self.complete_sql_predicate:
            priorities.extend((self.index_probe_scope, wave) for wave in self.indexed_waves(quick))
        if self.priority_ordering:
            scalar, _ = self._bounds(self.tree, self.sql, max_cost=(0, math.inf, math.inf))
            if isinstance(scalar, Q) and scalar and scalar != self.complete_sql_predicate:
                priorities.append((self.scope, scalar))
        return priorities

    def sql_queryset(self, *, ranked=False, settled=False):
        """Return a lazy queryset for the whole expression, or `None` if some terms still need external results.

        Set `ranked=True` to let a subclass’s `ranked_fields` and `priority_orderings` prioritize
        indexed matches. For a ranked search that needs a preview, the first call returns `None`.
        Use `settled=True` for the ordered queryset when serving later pages.
        """
        if isinstance(self.tree, bool):
            return self.scope if self.tree else self.scope.none()
        if len(self.sql) != len(self.terms):
            return None
        if ranked and (
            self.priority_ordering
            or (any(t.field in self.ranked_fields for t in self.indexed_evidence) and isinstance(self.indexed_bounds[0], Q))
        ):
            # Let the stream paint the first ranked page. Subsequent pages
            # use the same priority predicates in SQL, never the IDs of
            # every matching row. Explicit sorts need no relevance expression.
            if not settled:
                return None
            matches = self.scope.filter(self.complete_sql_predicate)
            if self.sql_priorities:
                waves = [When(q, then=Value(i)) for i, (_, q) in enumerate(self.sql_priorities)]
                return matches.alias(search_rank=Case(*waves, default=Value(len(waves)))).order_by("search_rank", *self.sql_ordering)
            return matches.order_by(*self.sql_ordering)
        return self.scope.filter(self.complete_sql_predicate)

    def stream_queryset(self, matches):
        """Pass the queryset from `sql_queryset()` to read primary keys as the database finds them.
        Explicit ordering takes precedence over early index matches. Set the search’s `stop_event`
        to cancel further reads.
        """
        qs = self.scope
        if not qs.query.order_by:
            # Every SQL operator uses the same proof/cost rules. Indexed
            # sufficient proofs can publish first, and a cheap branch of
            # a mixed operator need not wait for its JSON branch.
            quick, _ = self.indexed_bounds
            head = set()
            if isinstance(quick, Q) and quick != self.complete_sql_predicate:
                cheap_quick, _ = sql_predicate_bounds(quick, (0, math.inf, math.inf), cost=sql_predicate_cost)
                if isinstance(cheap_quick, Q):
                    for pk in self.sql_rows(self.indexed_witnesses(cheap_quick)):
                        head.add(pk)
                        yield pk
            if head:
                matches = matches.exclude(pk__in=head)
            remaining = qs.exclude(pk__in=head) if head else qs
            stream_operands = (
                self.streaming and not connections[qs.db].in_atomic_block and any(sql_predicate_cost(part)[0] for part in self.sql.values())
            )
            # Keep scalar matches first for fields with their own priority
            # ordering, even if JSON checks run in parallel.
            if (not stream_operands or self.priority_ordering) and sql_predicate_cost(self.complete_sql_predicate)[0]:
                cheap, _ = self._bounds(self.tree, self.sql, max_cost=(0, math.inf, math.inf))
                if isinstance(cheap, Q):
                    rows = remaining.filter(cheap).order_by().values_list("pk", flat=True)
                    for pk in self.sql_rows(rows.iterator(chunk_size=1)):
                        if not self.active():
                            return
                        yield pk
                    matches = matches.exclude(cheap)
                    remaining = remaining.exclude(cheap)
            if stream_operands:
                # Necessary cheap restrictions apply to every source.
                # Each remaining operator owns its reader; nested OR
                # and AND share the same bounded scheduling and proofs.
                _, possible = self._bounds(self.tree, self.sql, db=qs.db, max_cost=(0, 0, math.inf))
                if isinstance(possible, Q):
                    remaining = remaining.filter(possible)
                yield from self.stream_sql(self.sql_operands(), scope=remaining)
                return
        # On a sparse predicate, fetching a batch delays its first match
        # until SQLite finds the last one (or exhausts the collection).
        if not self.active():
            return
        for pk in self.sql_rows(matches.values_list("pk", flat=True).iterator(chunk_size=1 if self.streaming else PAGE_SIZE)):
            if not self.active():
                return
            yield pk

    def sql_operands(self):
        def collect(node):
            predicate = self._bounds(node, self.sql, db=self.scope.db)[1]
            # Keep cheap SQL groups together. Expensive groups expose their
            # operands without distributing AND over OR or duplicating work.
            fields = {term.field for term in leaves(node)}
            if getattr(node, "op", None) in {"and", "or"} and len(fields) > 1 and sql_predicate_cost(predicate)[:2] > (0, 0):
                # The same operator can share its relation scans and SQL
                # short-circuiting across values. Splitting every value into a
                # reader repeats those scans, especially for negated groups.
                groups, children = defaultdict(list), []
                for child in node.args:
                    fields = {term.field for term in leaves(child)}
                    if len(fields) == 1:
                        groups[next(iter(fields))].append(child)
                    else:
                        children.append(collect(child))
                for parts in groups.values():
                    children.append(collect(parts[0] if len(parts) == 1 else Expr(node.op, tuple(parts))))
                return Q(*children, _connector=Q.OR if node.op == "or" else Q.AND)
            # One child keeps this entire SQL predicate in a single reader,
            # including negated groups and terms sharing a relation scan.
            return Q(predicate)

        return collect(self.tree)

    def confirm_postings(self, ids, word=None):
        """Pass a page of primary keys from a search index and the `Term` they match as `word`.
        This records the term for each eligible ID and yields IDs that satisfy the full expression
        within the original queryset. Later pages can confirm additional terms for the same ID.
        """

        # A confirmed posting makes its word true in the whole expression.
        # Simplifying first avoids touching related rows or JSON fields to
        # prove branches that can no longer affect this candidate's membership.
        groups = defaultdict(list)
        for pk in ids:
            known = tuple(term for term, hits in self.word_hits.items() if term != word and pk in hits)
            groups[known].append(pk)
        plans = []
        for known, group in groups.items():
            expr = simplify(self.tree, dict.fromkeys((*known, word) if word is not None else known, True))
            if isinstance(expr, bool):
                certain, possible = expr, expr
            else:
                # Once only SQL operands remain, another index page cannot
                # resolve them. Verify this bounded candidate set now instead
                # of waiting for a broad posting list to finish. Otherwise keep
                # expensive proofs deferred while independent index facts arrive.
                cost = None if all(term in self.sql or term in self.exhausted_words for term in leaves(expr)) else (0, math.inf, math.inf)
                certain, possible = self._bounds(expr, self.sql, self.evidence, max_cost=cost)
            if possible is not False:
                cost = max(sql_predicate_cost(certain), sql_predicate_cost(possible))
                plans.append((cost, group, certain, possible))
        for _, group, certain, possible in sorted(plans, key=lambda plan: plan[0]):
            matches = {}
            for pk, hit in self.candidate_rows(group, certain, possible):
                self.hinted_ids[pk] = None
                if word is not None:
                    self.word_hits[word].add(self.key(pk))
                if hit:
                    matches[self.key(pk)] = pk
            yield from (matches[pk] for pk in group if pk in matches)
