from django.core.exceptions import FieldDoesNotExist
from django.db import models


class PagedQuerySet(models.QuerySet):
    """Use `objects = PagedQuerySet.as_manager()` on a model when a batch job needs to read and update many records.

    Call `paged_iterator()` on a filtered queryset. It reads 500 records at a time by default and closes
    each read before yielding the records. Use a unique, non-null ordering such as `pk` to resume from
    the last row. Your job decides which records to update.
    """

    def paged_iterator(self, chunk_size: int = 500):
        # Yield records in batches, closing each database read before you process the records.

        # Order by a unique, non-null field such as `pk` to resume after the last record in each batch. For
        # less predictable orderings the iterator uses offsets.
        # Django's iterator keeps one SQLite cursor open even between chunks.
        # Finishing each read limits lock waits when the caller also writes.
        pk_field = self.model._meta.pk.name
        raw_ordering = tuple(self.query.order_by or self.model._meta.ordering or (pk_field,))

        if any(not isinstance(term, str) or term == "?" for term in raw_ordering):
            offset = 0
            while True:
                batch = list(self[offset : offset + chunk_size])
                if not batch:
                    break
                yield from batch
                offset += chunk_size
            return

        ordering = []
        for term in raw_ordering:
            assert isinstance(term, str)
            descending = term.startswith("-")
            field_name = term[1:] if descending else term
            if field_name == "pk":
                field_name = pk_field
            ordering.append(f"-{field_name}" if descending else field_name)

        ordered_field_names = [term.removeprefix("-") for term in ordering]
        try:
            if any(self.model._meta.get_field(field_name).null for field_name in ordered_field_names):
                offset = 0
                while True:
                    batch = list(self[offset : offset + chunk_size])
                    if not batch:
                        break
                    yield from batch
                    offset += chunk_size
                return
        except (AttributeError, FieldDoesNotExist):
            offset = 0
            while True:
                batch = list(self[offset : offset + chunk_size])
                if not batch:
                    break
                yield from batch
                offset += chunk_size
            return

        unique_field_names = {pk_field, *(field.name for field in self.model._meta.fields if field.unique)}
        if not any(field_name in unique_field_names for field_name in ordered_field_names):
            offset = 0
            while True:
                batch = list(self[offset : offset + chunk_size])
                if not batch:
                    break
                yield from batch
                offset += chunk_size
            return

        last_values = None
        value_field_names = tuple(dict.fromkeys([*ordered_field_names, pk_field]))
        while True:
            batch_qs = self.order_by(*ordering)
            if last_values is not None:
                page_filter = models.Q()
                for idx, term in enumerate(ordering):
                    descending = term.startswith("-")
                    field_name = term[1:] if descending else term
                    prefix = {ordered_field_names[i]: last_values[i] for i in range(idx)}
                    comparison = "lt" if descending else "gt"
                    page_filter |= models.Q(**prefix, **{f"{field_name}__{comparison}": last_values[idx]})
                # Anchor the OR tie-breaks with an explicit leading range so
                # SQLite/PG can seek the existing order index instead of
                # rescanning its prefix for every keyset page.
                first_comparison = "lte" if ordering[0].startswith("-") else "gte"
                batch_qs = batch_qs.filter(
                    page_filter,
                    **{f"{ordered_field_names[0]}__{first_comparison}": last_values[0]},
                )

            batch_rows = list(batch_qs.values_list(*value_field_names)[:chunk_size])
            if not batch_rows:
                break

            pk_idx = value_field_names.index(pk_field)
            row_ids = [row[pk_idx] for row in batch_rows]
            rows_by_id = {obj.pk: obj for obj in self.filter(pk__in=row_ids).order_by()}

            for row in batch_rows:
                row_id = row[pk_idx]
                obj = rows_by_id.get(row_id)
                if obj is not None:
                    yield obj

            last_values = batch_rows[-1][: len(ordered_field_names)]
