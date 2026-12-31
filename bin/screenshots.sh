#!/usr/bin/env bash
# Run under xvfb-run with the installed wheel.
set -euo pipefail
out=$(realpath "$1")
providers=$(realpath tests/providers.py)
catalog=$(realpath tests/catalog)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
django-admin startproject library
cd library
cp "$providers" .
cp -r "$catalog" .
echo 'INSTALLED_APPS.append("catalog")' >> library/settings.py
uv run python manage.py migrate --run-syncdb --no-input -v 0
uv run python manage.py shell -v 0 -c 'from catalog.models import load_books; load_books()'
cat > "$work/bashrc" <<'RC'
PS1='\[\e[1;36m\]\W \[\e[1;32m\]$\[\e[0m\] '
export PYTHON_BASIC_REPL=1
RC

send() {
    xdotool type --delay 1 -- "$1"
    xdotool key Return
}

wait_for() {
    until grep -aqF "$1" "$work/terminal.log"; do
        if ! kill -0 "$term" 2>/dev/null || grep -aq Traceback "$work/terminal.log"; then
            cat "$work/terminal.log"
            exit 1
        fi
        sleep 0.05
    done
}

xterm -u8 +lc -fa 'DejaVu Sans Mono' -fs 13 -geometry 84x15 -b 20 \
    -fg '#e2e8f0' -bg '#101923' -xrm 'XTerm*color10: #75d8a6' \
    -xrm 'XTerm*color14: #63d7ed' -xrm 'XTerm*color3: #f5cc72' \
    -e script -qefc "bash --rcfile $work/bashrc -i" "$work/terminal.log" &
term=$!
window=$(xdotool search --sync --onlyvisible --pid "$term" | head -1)
xdotool windowfocus "$window"
send 'uv run python manage.py shell -v 0'
wait_for '>>>'
send 'from django_abx_search.backends import get_backend, iter_backend_content_ids'
send 'from providers import backends'
send 'backend = get_backend(backends, {})'
send 'backend.name'
send 'ids = iter_backend_content_ids(backend, "Jane Austen", environ={}, timeout=5)'
send 'books = Book.objects.filter(pk__in=ids).order_by("title")'
send 'list(books.values_list("title", flat=True))'
wait_for 'Sense and Sensibility'
import -window "$window" "$out/author.png"
xdotool windowsize --sync --usehints "$window" 88 10
xdotool key ctrl+l
send 'from django_abx_search.backends import iter_query_search_ids'
send 'config = {"SEARCH_BACKEND_ENGINE": "exact-title"}'
send 'backend = get_backend(backends, config)'
send 'backend.name'
send 'ids = iter_backend_content_ids(backend, "Persuasion", environ={}, timeout=5)'
send 'matches = Book.objects.filter(pk__in=iter_query_search_ids(ids))'
send 'matches.values_list("title", "author").get()'
wait_for "('Persuasion', 'Jane Austen')"
import -window "$window" "$out/title.png"
xdotool windowsize --sync --usehints "$window" 88 14
xdotool key ctrl+l
send 'from threading import Event'
send 'from django_abx_search.backends import get_available_backends'
send 'config = {"AUTHOR_ENABLED": False, "TITLE_ENABLED": False}'
send 'list(get_available_backends(backends, config))'
send 'backend = get_backend(backends, config)'
send 'backend.name'
send 'ids = iter_backend_content_ids(backend, "Adventures", environ={}, timeout=5,'
send '                               paginate_words=True, stop_event=Event())'
send 'first = Book.objects.filter(pk__in=iter_query_search_ids(ids, max_results=2))'
send 'list(first.order_by("title").values_list("title", flat=True))'
wait_for 'The Adventures of Sherlock Holmes'
import -window "$window" "$out/scan.png"
xdotool windowsize --sync --usehints "$window" 88 11
xdotool key ctrl+l
send 'from django_abx_search.backends import filter_search_ids'
send 'books = Book.objects.filter(author="Jane Austen")'
send 'ids = [1342, 105, 35, 158]'
send 'matches = filter_search_ids(books, ids, ranked=True)'
send 'for book in matches.order_by("search_rank"):'
send '    print(book.pk, book.title)'
send ''
wait_for '158 Emma'
import -window "$window" "$out/ranked.png"
xdotool windowsize --sync --usehints "$window" 88 15
xdotool key ctrl+l
send 'from django_abx_search.language import parse, leaves, simplify, substring'
send 'fields = {"title", "author"}'
send "query = parse('author:\"Jane Austen\" AND title:^Pride', operators=fields)"
send 'query.op'
send 'author, title = leaves(query)'
send 'author'
send 'title'
wait_for "Term(field='title', value='Pride', items=(), lookups=('startswith',))"
import -window "$window" "$out/query.png"
xdotool windowsize --sync --usehints "$window" 82 9
xdotool key ctrl+l
send 'books = Book.objects.filter(substring(author.field, author))'
send 'list(books.order_by("title").values_list("title", flat=True))'
wait_for "Sense and Sensibility"
send 'simplify(query, {author: True})'
send 'matches = books.filter(substring(title.field, title))'
send 'matches.values_list("title", "author").get()'
wait_for "('Pride and Prejudice', 'Jane Austen')"
import -window "$window" "$out/matches.png"
xdotool key ctrl+l
send "query = parse('author:\"Jane Austen\" ~title:pride', operators=fields)"
send 'author, remove = leaves(query)'
send 'simplify(query, {author: True}).op'
send 'kept = books.exclude(substring(remove.field, remove))'
send 'list(kept.order_by("title").values_list("title", flat=True))'
wait_for "['Emma', 'Persuasion', 'Sense and Sensibility']"
import -window "$window" "$out/exclude.png"
xdotool windowsize --sync --usehints "$window" 84 13
xdotool key ctrl+l
send 'from django_abx_search.language.search import SQLSearch'
send 'books = Book.objects.order_by("title")'
send 'query = parse("author_count__gt:2 author:Wells", operators=fields)'
send 'def condition(term):'
send '    return substring("author", term)'
xdotool key Return
send 'search = SQLSearch(books, query, condition, count_field="author")'
send 'matches = search.sql_queryset()'
send 'list(matches.values_list("title", flat=True))'
wait_for "The War of the Worlds"
send 'list(search.stream_queryset(matches))'
wait_for "[159, 35, 36]"
import -window "$window" "$out/sql.png"
send 'exit()'
send 'exit'
wait "$term"
