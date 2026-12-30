"""Search books by author, exact title or a word in the title."""

from catalog.models import Book


class Author:
    name = "author"
    enabled_key = "AUTHOR_ENABLED"

    class config:
        search_scan = False

    def search_content_ids(self, query, *, environ, timeout, stop_event):
        return Book.objects.filter(author=query).order_by("title").values_list("pk", flat=True).iterator()


class Title:
    name = "exact_title"
    enabled_key = "TITLE_ENABLED"

    class config:
        search_scan = False

    def search_content_ids(self, query, *, environ, timeout, stop_event):
        return Book.objects.filter(title=query).values_list("pk", flat=True).iterator()


class Word:
    name = "word"
    enabled_key = "WORD_ENABLED"

    class config:
        search_scan = True

    def search_word_pages(self, query, *, environ, timeout):
        ids = Book.objects.filter(title__icontains=query).order_by("title").values_list("pk", flat=True)
        offset = 0
        while page := list(ids[offset : offset + 2]):
            yield page
            offset += len(page)


backends = {provider.name: provider for provider in (Author(), Title(), Word())}
