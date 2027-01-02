// Parse into a template so discarded result previews never start loading.
function searchFragment(html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    template.content.querySelectorAll('script').forEach(script => script.remove());
    return template.content;
}

function syncSearchRows(current, incoming, retained = 0, idKey = 'resultId') {
    // Keep live browsing contexts attached. Even removing and reinserting the
    // same iframe node starts a new navigation in its embedded document.
    const next = Array.from(incoming.children);
    const keep = new Set(next.map(row => row.dataset[idKey]).filter(Boolean));
    const existing = new Map();
    for (const row of Array.from(current.children).slice(retained)) {
        const id = row.dataset[idKey];
        if (keep.has(id)) existing.set(id, row);
        else row.remove();
    }
    const added = [];
    const tail = document.createDocumentFragment();
    let cursor = current.children[retained] || null;
    for (const fresh of next) {
        const row = existing.get(fresh.dataset[idKey]);
        if (!row) {
            if (cursor) current.insertBefore(fresh, cursor);
            else tail.append(fresh);
            added.push(fresh);
            continue;
        }
        if (row !== cursor) {
            if (current.moveBefore) current.moveBefore(row, cursor);
            else current.insertBefore(row, cursor);
        }
        // Rank can change when a provisional page settles. Keep client state
        // such as selection and expanded tags on the original element.
        const rank = Array.from(fresh.classList).find(name => name.startsWith('search-rank-'));
        for (const name of Array.from(row.classList)) {
            if (name.startsWith('search-rank-') && name !== rank) row.classList.remove(name);
        }
        if (rank && !row.classList.contains(rank)) row.classList.add(rank);
        cursor = row.nextElementSibling;
    }
    // In the usual append-only wave this is the only write to the live list.
    if (tail.childElementCount) current.append(tail);
    return added;
}

function searchProgress(pageSize, {matching = 'Matching results', checked = 'Results checked', providers = {}} = {}) {
    const bar = document.createElement('progress');
    bar.max = pageSize;
    // Until the stream supplies a count, a zero-length bar suggests the
    // search has stalled. Native progress stays indeterminate without value.
    bar.setAttribute('aria-label', 'Searching');
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    const use = document.createElementNS(icon.namespaceURI, 'use');
    icon.setAttribute('aria-hidden', 'true');
    icon.append(use);
    const label = document.createTextNode('Searching…');
    const numbers = document.createTextNode('');
    const clock = document.createElement('span');
    clock.className = 'search-phase-time';
    // Announce phase changes, without reading the ticking clock every second.
    clock.setAttribute('aria-live', 'off');
    const details = document.createElement('span');
    details.append(label, numbers, clock);
    const phases = {
        planning: ['Planning query', 'search'], sql: ['SQL', 'database'], json: ['SQL · JSON', 'database'], matching: [matching, 'search'],
        links: ['FS · links', 'link'], files: ['FS · files', 'file'],
        provider: ['Index', 'database'], queue: ['Worker queue', 'puzzle'],
    };
    let state, verifying = false, received = performance.now(), timer;
    function tick() {
        const delta = performance.now() - received;
        const seconds = Math.floor(((state?.ms || 0) + delta) / 1000);
        let text = seconds || state ? seconds + 's' : '';
        if (state?.limit != null) text += '/' + Math.round(state.limit) + 's';
        if (state?.idle != null) text += ' · idle ' + Math.floor((state.idle + delta) / 1000) + '/' + state.stall + 's';
        if (text !== clock.textContent) clock.textContent = text;
    }
    return {
        show(status) {
            if (bar.parentNode !== status) status.replaceChildren(bar, ' ', details);
            status.hidden = false;
            if (!timer && clock.parentNode) { tick(); timer = setInterval(tick, 1000); }
        },
        stop() { clearInterval(timer); timer = null; },
        count(value) {
            if (!verifying && state?.phase !== 'rendering' && value > 0) {
                bar.setAttribute('aria-label', 'Matches found for first page');
                bar.value = Math.min(value, pageSize);
            }
        },
        work(line) {
            if (!line.startsWith('work ')) return false;
            state = JSON.parse(line.slice(5));
            if (state.phase === 'rendering') {
                this.stop();
                bar.value = bar.max;
                bar.removeAttribute('aria-valuetext');
                bar.setAttribute('aria-label', 'Search complete');
                details.textContent = ' Loading results…';
                return true;
            }
            received = performance.now();
            const [name, symbol] = phases[state.phase] || phases.matching;
            const sprite = document.querySelector('.django-search-query-input')?.dataset.icons;
            if (sprite) {
                use.setAttribute('href', sprite + '#' + symbol);
                if (!icon.parentNode) details.prepend(icon);
            }
            const providerName = Object.hasOwn(providers, state.provider) ? providers[state.provider] : state.provider;
            label.data = providerName ? name + ' · ' + providerName : name;
            numbers.data = state.checked || state.total != null
                ? ' · ' + state.checked.toLocaleString() + (state.total == null ? '' : '/' + state.total.toLocaleString()) + ' checked'
                : '';
            clock.title = state.limit == null ? 'Phase elapsed' : 'Phase elapsed / timeout';
            if (state.idle != null) clock.title += ' · idle since last worker output / stall timeout';
            if (!verifying && (state.checked || state.total != null || ['links', 'files'].includes(state.phase))) {
                verifying = true;
                // Without a denominator, the checked count advances and the
                // track stays still. A native indeterminate bar would loop.
                bar.value = 0;
                bar.setAttribute('aria-label', checked);
                bar.setAttribute('aria-valuetext', 'Total unknown');
            }
            if (state.total > 0) {
                bar.max = state.total;
                bar.value = state.checked;
                bar.removeAttribute('aria-valuetext');
            }
            tick();
            return true;
        },
    };
}
function searchResultFragment(line) {
    if (line.startsWith('error ')) throw new Error(line.slice(6));
    const separator = line.indexOf(' ');
    if (separator === -1 || !['first', 'rows'].includes(line.slice(0, separator))) return null;
    const {html, headers, count, done} = JSON.parse(line.slice(separator + 1));
    return {response: new Response(html, {headers}), count, done};
}

// Await each fragment before reading the next one. Its retained prefix refers
// to the rows installed by the previous fragment, even within one HTTP chunk.
async function readSearchStream(response, progress, renderResults, updateCount) {
    if (response.status === 400) throw new Error(await response.text());
    if (!response.ok || !response.body || !(response.headers.get('Content-Type') || '').startsWith('text/plain')) {
        throw new Error('Unexpected search stream response');
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '', count = 0;
    while (true) {
        const result = await reader.read();
        buffer += decoder.decode(result.value, {stream: !result.done});
        const lines = buffer.split('\n');
        buffer = lines.pop();
        for (const line of lines) {
            if (!line.trim() || progress.work(line.trim())) continue;
            const fragment = searchResultFragment(line);
            if (fragment) {
                count = fragment.count;
                await renderResults(fragment.response, count, fragment.done);
            } else {
                count = parseInt(line.trim(), 10);
            }
        }
        progress.count(count);
        updateCount?.(count);
        if (result.done) return;
    }
}

// Django change lists and read-only lists use the same stream. Only the
// editable list replaces action forms and maintains Django's checkbox array.
function changelistSearch({
    fetchSearch, pageSize, labels, initialForm, readOnly = false, infiniteScroll = false,
    headerPrefix = 'X-Search-', statusClass = 'search-stream-status',
    idKey = 'resultId', rowContainer = '[data-result-rows]', acrossSelector = '.across-options',
    countSelector = '.public-count', loading = 'Searching matching results...',
    prepareQuery, initRows, initActions, refreshLinks, loadPagination, sortRows,
}) {
    const pageParam = readOnly ? 'page' : 'p';
    const rowsSelector = '#result_list tbody, .cards, ' + rowContainer;
    let activeSearch = null;
    let searchTimer;
    let interrupted = false;

    function stopSearchTimer() {
        clearInterval(searchTimer);
        searchTimer = null;
    }

    function watchSearchInput(streamSearch) {
        // The operator editor emits input on q for committed edits, including
        // paste, undo, and suggestions. Ignore its provisional composition text.
        document.addEventListener('input', ({target}) => {
            const form = target.form;
            if (form?.id !== 'changelist-search' || target.name !== 'q') return;
            // A manual response can replace the editor. Automatic results keep it
            // attached, so let those arrive until the next query supersedes them.
            if (activeSearch && !activeSearch.automatic) {
                interrupted = true;
                activeSearch.abort();
                clearSearchLoading(activeSearch);
            }
            if (searchTimer) return;
            // Read the latest text on a fixed cadence, even during continuous
            // typing. The first tick without a change stops the interval.
            searchTimer = setInterval(() => {
                if (!form.isConnected) return stopSearchTimer();
                const params = new URL(location.href).searchParams;
                const query = target.value.trim();
                if (!interrupted && query === (params.get('q') || '') &&
                    (form.elements.search_mode?.value || 'query') === (params.get('search_mode') || 'query')) return stopSearchTimer();
                if (query) streamSearch(form, true);
                // Clearing a search uses the list's normal, filter-preserving GET.
                else if (params.get('q')) form.requestSubmit();
                else stopSearchTimer();
            }, 1500);
        });
        document.addEventListener('compositionstart', ({target}) => {
            if (target.closest('#changelist-search')) stopSearchTimer();
        });
    }

    function startSearch(eventOrForm, automatic) {
        const submitted = eventOrForm instanceof Event;
        const form = submitted ? eventOrForm.target : eventOrForm;
        if (form?.id !== 'changelist-search') return;
        if (submitted) stopSearchTimer();
        const query = form.elements.q.value.trim();
        if (!query && (automatic || submitted)) return;

        if (submitted) eventOrForm.preventDefault();
        const listUrl = new URL(location.href);
        listUrl.searchParams.set('q', query);
        listUrl.searchParams.set('search_mode', form.elements.search_mode?.value || 'query');
        if (automatic || submitted) {
            // A new search replaces the results, including the target of any
            // in-page link. Keep the fragment on an initial page load.
            listUrl.hash = '';
            if (prepareQuery?.(listUrl, query, automatic) === false) return stopSearchTimer();
            listUrl.searchParams.delete('p');
            listUrl.searchParams.delete('page');
        }

        // Enter always supersedes an automatic stream, even for the same text.
        // A duplicate submission during initial page load can reuse its stream.
        if (activeSearch && !activeSearch.automatic && !activeSearch.signal.aborted && activeSearch.listUrl === listUrl.href) return;
        activeSearch?.abort();
        const controller = new AbortController();
        controller.automatic = automatic;
        controller.listUrl = listUrl.href;
        // Disconnect speculative work promptly. Explicit submissions keep the
        // normal provider deadlines, including long-running content searches.
        if (automatic) {
            controller.timeout = setTimeout(() => {
                controller.timedOut = true;
                controller.abort();
            }, 8000);
        }
        interrupted = false;
        activeSearch = controller;
        return {controller, listUrl};
    }

    function finishSearch(controller, failed) {
        clearTimeout(controller.timeout);
        controller.progress.stop();
        if (activeSearch !== controller) return;
        if (!failed) clearSearchLoading(controller);
        if (controller.timedOut) {
            interrupted = true;
            const status = document.querySelector('.search-empty-state p')
                || document.querySelector('.' + statusClass);
            if (status) {
                status.textContent = 'Search timed out. Press Enter to retry.';
                status.hidden = false;
            }
        }
        activeSearch = null;
    }

    // Follow Django's next links after the search settles. Otherwise a partial
    // search could replace or reorder a page we have just appended.
    let paging;
    function watchNextPage() {
        const form = document.getElementById('changelist-form');
        const footer = form?.querySelector('.changelist-footer');
        const rows = form?.querySelector('.cards, ' + rowContainer);
        if (!footer || !rows || !window.IntersectionObserver) return;
        let nav = footer.querySelector('.queryset-pagination');
        if (!nav) return;
        const controller = new AbortController();
        paging = controller;
        const summary = form.querySelector('.action-summary');
        const seen = new Set(Array.from(rows.children, row => row.dataset[idKey]));
        footer.classList.add('infinite-scroll');
        let watching = false;
        function observeNext() {
            if (watching || !nav.querySelector('a[rel="next"]')) return;
            watching = true;
            // Grouped rows may still be hidden until the next animation frame.
            requestAnimationFrame(() => {
                if (!form.isConnected || controller.signal.aborted) return;
                // Observe the last card even if the scroll pane clips the footer.
                const last = rows.lastElementChild;
                const card = last?.matches('.card') ? last : last?.querySelector(':scope > .card:last-child');
                observer.observe(card || footer);
            });
        }
        const observer = new IntersectionObserver(async entries => {
            if (!entries.some(entry => entry.isIntersecting) || controller.signal.aborted) return;
            observer.disconnect();
            // A hidden viewer leaves the footer in view indefinitely. Never walk
            // the collection when none of the requested rows can be displayed.
            if (getComputedStyle(rows.hidden ? rows.parentElement : rows).display === 'none') {
                watching = false;
                return;
            }
            const link = nav.querySelector('a[rel="next"]');
            if (!link) return;
            footer.setAttribute('aria-busy', 'true');
            try {
                const response = await fetch(link.href, {
                    signal: controller.signal,
                    headers: {[headerPrefix + 'Rows']: '0', [headerPrefix + 'Fragment']: 'rows'}
                });
                if (!response.ok || response.redirected) throw new Error('Could not load next page');
                const doc = searchFragment(await response.text());
                if (!form.isConnected || controller.signal.aborted) return;
                const incoming = doc.querySelector('#content-main')?.querySelector('.cards, ' + rowContainer);
                const next = doc.querySelector('.queryset-pagination');
                // A search can expire or a record can be added between offsets.
                // Never append a provisional first page or duplicate action inputs.
                const requested = new URL(link.href, location.href).searchParams.get(pageParam);
                if (!incoming || next?.querySelector('[aria-current="page"]')?.textContent !== requested) {
                    throw new Error('Unexpected result page');
                }
                const across = form.querySelector('input.select-across')?.value === '1';
                const added = [];
                for (const row of Array.from(incoming.children)) {
                    const id = row.dataset[idKey];
                    if (!id || seen.has(id)) continue;
                    seen.add(id);
                    const box = row.querySelector('input.action-select');
                    if (box && across) {
                        box.checked = true;
                        box.closest('.card')?.classList.add('selected-card');
                    }
                    added.push(row);
                }
                rows.append(...added);
                initRows?.(added);
                if (summary) {
                    // Multiple cards can represent a single selectable record.
                    summary.dataset.pageCount = String(seen.size);
                    summary.querySelector('.action-counter').dataset.actionsIcnt = String(seen.size);
                    form.dispatchEvent(new Event('change', {bubbles: true}));
                }
                nav = next;
                watching = false;
            } catch (error) {
                if (controller.signal.aborted || !form.isConnected) return;
                // Retain a working manual Next link when automatic loading fails.
                footer.querySelector('.queryset-pagination')?.replaceWith(nav);
                footer.classList.remove('infinite-scroll');
            } finally {
                footer.removeAttribute('aria-busy');
            }
        }, {rootMargin: '0px 0px 360px'});
        const options = {passive: true, signal: controller.signal};
        controller.signal.addEventListener('abort', () => observer.disconnect(), {once: true});
        // IntersectionObserver reports the initial layout, even without user
        // input. Arm it once per scroll, ignoring the sidebar and filter pane.
        document.addEventListener('scroll', event => {
            const pane = event.target === document ? document.scrollingElement : event.target;
            if (pane?.contains(rows) && pane.scrollTop > 0) observeNext();
        }, {...options, capture: true});
        // A short first page can't produce a scroll event. A downward wheel
        // gesture or upward swipe over the results still requests the next page.
        form.addEventListener('wheel', event => {
            if (event.deltaY > 0) observeNext();
        }, options);
        let touchY;
        form.addEventListener('touchstart', event => { touchY = event.touches[0].clientY; }, options);
        form.addEventListener('touchmove', event => {
            if (event.touches[0].clientY < touchY) observeNext();
        }, options);
    }

    function setSearchLoading(controller) {
        if (activeSearch !== controller) return;
        var form = document.querySelector('form#changelist-search');
        if (!form) return;
        var toolbar = form.closest('#toolbar');
        if (!toolbar) return;
        var status = toolbar.parentElement.querySelector('.' + statusClass);
        if (!status) {
            status = document.createElement('span');
            status.className = statusClass;
            status.setAttribute('role', 'status');
            status.setAttribute('aria-live', 'polite');
            toolbar.after(status);
        }
        controller.progress.show(status);
        form.setAttribute('aria-busy', 'true');
    }

    function clearSearchLoading(controller) {
        if (activeSearch && activeSearch !== controller) return;
        var form = document.querySelector('form#changelist-search');
        if (!form) return;
        var toolbar = form.closest('#toolbar');
        if (!toolbar) return;
        var status = toolbar.parentElement.querySelector('.' + statusClass);
        if (status) status.hidden = true;
        form.removeAttribute('aria-busy');
    }

    function setChangelistSearchingState(controller) {
        if (activeSearch !== controller) return;
        var changelist = document.getElementById("changelist");
        if (!changelist) return;

        var results = changelist.querySelector(".results, .cards");
        if (!results) {
            results = document.createElement("div");
            var toolbar = changelist.querySelector("#toolbar");
            if (toolbar && toolbar.nextSibling) {
                toolbar.parentNode.insertBefore(results, toolbar.nextSibling);
            } else {
                changelist.appendChild(results);
            }
        }
        results.className = "results search-empty-state";
        while (results.firstChild) results.removeChild(results.firstChild);
        var message = document.createElement("p");
        message.textContent = loading;
        results.appendChild(message);

        // These controls describe the old membership (and its selection).
        // The first result fragment restores the normal controls for this query.
        if (readOnly) {
            changelist.querySelector('.public-pagination')?.replaceChildren();
            changelist.querySelectorAll('.action-total-count, [data-mobile-count]').forEach(node => node.replaceChildren());
        } else {
            changelist.querySelectorAll(".paginator, .actions, .action-summary").forEach(node => node.remove());
        }
        return message;
    }

    function streamSearch(eventOrForm, automatic = false) {
        var search = startSearch(eventOrForm, automatic);
        if (!search) return;
        paging?.abort();
        var {controller, listUrl} = search;
        controller.progress = searchProgress(pageSize, labels);
        setSearchLoading(controller);
        var requestedStart = Math.max(0, (Number(listUrl.searchParams.get(pageParam)) - 1) * pageSize);
        // A later page can already be populated by the previous stream. Keep
        // it usable while this navigation resumes the search from its beginning.
        var searchMessage = !requestedStart || !Array.from(document.querySelector(rowsSelector)?.children || [])
                .some(row => row.dataset[idKey] || row.matches('.card'))
            ? setChangelistSearchingState(controller) : null;
        var token;
        var failed = false;
        var renderedRows = null;
        var finished = false;
        function replaceRegionFromDocument(doc, selector) {
            const next = doc.querySelector(selector);
            const current = document.querySelector(selector);
            if (next && current && !next.isEqualNode(current)) current.replaceChildren(...next.childNodes);
        }
        var previousSize = 0;
        // Django Actions closes over this array for shift-click and select-all.
        // Keep that binding valid when the stream adds or removes checkboxes.
        var actionCheckboxes = [];

        function failSearch(error) {
            if (activeSearch !== controller || controller.signal.aborted || error.name === "AbortError") return;
            failed = true;
            controller.abort();
            clearSearchLoading(controller);
            if (searchMessage?.isConnected) {
                searchMessage.textContent = error.message || "Search could not finish.";
            } else {
                var status = document.querySelector('#changelist .' + statusClass);
                if (status) {
                    status.textContent = error.message || "Search could not finish.";
                    status.hidden = false;
                }
            }
        }

        function updateCount(resultVersion) {
            // A SQL page token covers the page and its lookahead only. Its row
            // count cannot replace the collection total supplied by the paginator.
            if (token || finished || !renderedRows?.isConnected) return;
            const main = document.getElementById("content-main");
            const summary = main.querySelector(".action-summary");
            const text = resultVersion.toLocaleString() + "+";
            const footer = main.querySelector("[data-pagination-count]");
            if (footer && footer.textContent !== text) footer.textContent = text;
            if (!summary || (summary.dataset.displayCount === String(resultVersion) && summary.dataset.countExact === "false" &&
                    summary.dataset.countCached === "false")) return;
            summary.dataset.resultCount = summary.dataset.fullResultCount = summary.dataset.displayCount = String(resultVersion);
            summary.dataset.countExact = summary.dataset.countCached = "false";
            const total = summary.querySelector(".action-match-count-static");
            if (total) total.textContent = text;
            const options = summary.querySelector(acrossSelector);
            if (options) options.hidden = resultVersion <= Number(summary.dataset.pageCount);
            main.querySelector("#changelist-form")?.dispatchEvent(new Event("change", {bubbles: true}));
        }

        function renderResults(response, count, done) {
            finished = done;
            if (!response.ok) throw new Error("Could not load search results");
            const retained = Number(response.headers.get(headerPrefix + 'Retained'));
            return response.text().then(function(html) {
                if (controller.signal.aborted) return;
                var doc = searchFragment(html);
                var nextMain = doc.getElementById("content-main");
                var currentMain = document.getElementById("content-main");
                if (readOnly) {
                    if (!renderedRows) refreshLinks?.(doc, listUrl.searchParams);
                    // The count menu is already bound to the live trigger.
                    // Update its labels in place so it survives successive searches.
                    replaceRegionFromDocument(doc, '.action-total-count');
                    replaceRegionFromDocument(doc, '[data-mobile-count]');
                    const summary = currentMain.querySelector('.action-summary');
                    const nextSummary = nextMain.querySelector('.action-summary');
                    if (summary && nextSummary) Object.assign(summary.dataset, nextSummary.dataset);
                    replaceRegionFromDocument(doc, countSelector);
                    // Empty states and tables share the results container. Only
                    // reconcile rows when both responses contain an actual table.
                    renderedRows = currentMain.querySelector('#result_list tbody');
                    if (renderedRows && nextMain.querySelector('#result_list tbody')) {
                        replaceRegionFromDocument(doc, '#result_list caption');
                        const added = syncSearchRows(renderedRows, nextMain.querySelector('#result_list tbody'), retained, idKey);
                        initRows?.(added);
                    } else {
                        currentMain.querySelector('.results').replaceWith(nextMain.querySelector('.results'));
                        renderedRows = currentMain.querySelector('#result_list tbody');
                        if (renderedRows) initRows?.(Array.from(renderedRows.children));
                    }
                    const footer = nextMain.querySelector('.public-pagination');
                    if (footer) currentMain.querySelector('.public-pagination')?.replaceWith(footer);
                    setSearchLoading(controller);
                } else {
                    var nextRows = nextMain?.querySelector(rowsSelector);
                    if (renderedRows?.isConnected && nextRows && renderedRows.tagName === nextRows.tagName) {
                        const across = currentMain.querySelector('input.select-across')?.value === '1';
                        const added = syncSearchRows(renderedRows, nextRows, retained, idKey);
                        if (added.length) sortRows?.(renderedRows);
                        const boxes = renderedRows.querySelectorAll('input.action-select');
                        actionCheckboxes.splice(0, actionCheckboxes.length, ...boxes);
                        for (const row of added) {
                            const box = row.querySelector('input.action-select');
                            if (across && box) {
                                box.checked = true;
                                row.classList.add(row.matches('tr') ? 'selected' : 'selected-card');
                            }
                        }
                        if (added.length || renderedRows.children.length !== previousSize) {
                            initRows?.(added);
                        }
                        previousSize = renderedRows.children.length;
                        const summary = currentMain.querySelector('.action-summary');
                        const nextSummary = nextMain.querySelector('.action-summary');
                        if (summary && nextSummary) {
                            for (const key of ['pageCount', 'resultCount', 'fullResultCount', 'countExact', 'displayCount', 'countCached']) {
                                if (summary.dataset[key] !== nextSummary.dataset[key]) summary.dataset[key] = nextSummary.dataset[key];
                            }
                            const counter = summary.querySelector('.action-counter');
                            counter.dataset.actionsIcnt = String(boxes.length);
                            const toggle = currentMain.querySelector('#action-toggle');
                            if (toggle) toggle.checked = boxes.length > 0 && Array.from(boxes).every(box => box.checked);
                            const options = summary.querySelector(acrossSelector);
                            if (options) options.hidden = nextSummary.querySelector(acrossSelector).hidden;
                            const total = summary.querySelector('.action-total-count');
                            const nextTotal = nextSummary.querySelector('.action-total-count');
                            if (total.innerHTML !== nextTotal.innerHTML) total.replaceChildren(...nextTotal.childNodes);
                            currentMain.querySelector('#changelist-form').dispatchEvent(new Event('change', {bubbles: true}));
                        }
                        const footer = currentMain.querySelector('.paginator');
                        const nextFooter = nextMain.querySelector('.paginator');
                        if (footer && nextFooter && !footer.isEqualNode(nextFooter)) footer.replaceWith(nextFooter);
                    } else if (nextMain?.querySelector("#changelist") && currentMain) {
                        // Capture at replacement time: a user can select rows while this
                        // refresh is in flight. New matches inherit an all-results selection.
                        var selectedIds = new Set(Array.from(currentMain.querySelectorAll('input.action-select:checked'), function(input) { return input.value; }));
                        var selectAcross = currentMain.querySelector('input.select-across')?.value === '1';
                        refreshLinks?.(doc, listUrl.searchParams);
                        if (automatic) {
                            // Keep the live editor, caret, undo stack and mobile keyboard
                            // attached. The filter toggles close over one another.
                            for (const selector of ['#changelist-form', '#changelist-filter', '#changelist-toolbar-filter-toggle']) {
                                currentMain.querySelector(selector)?.replaceWith(nextMain.querySelector(selector));
                            }
                            currentMain.querySelector('#changelist').className = nextMain.querySelector('#changelist').className;
                            nextMain = currentMain;
                        } else {
                            currentMain.replaceWith(nextMain);
                        }
                        renderedRows = nextRows;
                        previousSize = nextRows?.children.length || 0;
                        actionCheckboxes = Array.from(nextMain.querySelectorAll("tr input.action-select"));
                        if (window.Actions && actionCheckboxes.length) window.Actions(actionCheckboxes);
                        initActions?.();
                        window.djangoAdminChangeList?.initFilters();
                        nextMain.querySelectorAll('input.action-select').forEach(function(input) {
                            input.checked = selectAcross || selectedIds.has(input.value);
                            input.closest('tr')?.classList.toggle('selected', input.checked);
                            input.closest('.card')?.classList.toggle('selected-card', input.checked);
                        });
                        // Let Django recompute its checkbox/count UI before restoring
                        // select_across, which is independent of the current page size.
                        var checkbox = nextMain.querySelector('input.action-select');
                        if (checkbox) checkbox.dispatchEvent(new Event('change', {bubbles: true}));
                        if (selectAcross) nextMain.querySelector('.actions .question a')?.click();
                        nextMain.querySelectorAll('input.select-across').forEach(function(input) { input.value = selectAcross ? '1' : '0'; });
                        if (selectAcross) nextMain.querySelector('.actions .question a')?.click();
                        nextMain.querySelector('#changelist-form')?.dispatchEvent(new Event('change', {bubbles: true}));
                        setSearchLoading(controller);
                        history.replaceState(null, "", listUrl);
                    } else {
                        throw new Error("Missing search results");
                    }
                }
                updateCount(count);
                loadPagination?.();
            });
        }

        // Layout navigation must use the submitted query even while the old
        // toolbar is still displayed and streamed results are in flight.
        history.replaceState(null, "", listUrl);
        fetchSearch(listUrl, controller)
            .then(async function(response) {
                token = response.headers.get(headerPrefix + 'Page');
                if (response.status === 204) {
                    const headers = {'X-Requested-With': 'XMLHttpRequest', [headerPrefix + 'Fragment']: 'rows'};
                    return renderResults(await fetch(listUrl, {headers, signal: controller.signal, priority: automatic ? 'low' : 'auto'}), 0, true);
                }
                return readSearchStream(response, controller.progress, renderResults, updateCount);
            })
            .catch(failSearch)
            .finally(() => {
                finishSearch(controller, failed);
                if (infiniteScroll && !failed && !controller.signal.aborted && !activeSearch) watchNextPage();
            });
    }

    watchSearchInput(streamSearch);
    if (initialForm) streamSearch(initialForm);
    if (infiniteScroll && !activeSearch) watchNextPage();
    return streamSearch;
}
