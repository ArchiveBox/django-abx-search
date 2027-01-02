{
    // Streamed results replace the filter panel and its toolbar button together.
    // Bind the new pair without adding another handler to the previous controls.
    function initFilters() {
        const storageKey = 'admin-filters-collapsed'
        const toggle = document.getElementById('changelist-filter-toggle')
        const toolbarToggle = document.getElementById('changelist-toolbar-filter-toggle')
        if (!toggle || toggle.dataset.filtersReady) return
        toggle.dataset.filtersReady = '1'
        function applyState(collapsed) {
            document.body.classList.toggle('filters-collapsed', collapsed)
            toggle.textContent = collapsed ? toggle.dataset.showLabel : toggle.dataset.hideLabel
            toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true')
            toolbarToggle?.setAttribute('aria-expanded', String(!collapsed))
        }

        function toggleFilters() {
            const collapsed = !document.body.classList.contains('filters-collapsed')
            try { localStorage.setItem(storageKey, String(collapsed)); } catch (_) {}
            applyState(collapsed)
        }
        toggle.addEventListener('click', toggleFilters)
        toolbarToggle?.addEventListener('click', toggleFilters)
        try { applyState(localStorage.getItem(storageKey) !== 'false') } catch (_) {}
    }

    // Submit through Django's original button so its formset warnings,
    // selected rows and top/bottom action index stay intact.
    function submitAction(container, action) {
        const actionInput = container.querySelector('select[name=action]')
        actionInput.value = action
        actionInput.dispatchEvent(new Event('change', { bubbles: true }))
        container.querySelector('button[name="index"]').click()
    }

    function bindActionButtons(container, submit) {
        // A menu either chooses an action or supplies the destination for a fixed one.
        // An empty destination can be valid, so compare against the actual placeholder.
        container.querySelectorAll('[data-action-menu] select').forEach(function(select) {
            select.addEventListener('change', function() {
                if (select.value === select.dataset.resetSelection) return
                submit(select.closest('[data-action-menu]').dataset.actionMenu || select.value, select)
            })
        })
        container.querySelectorAll('button[data-admin-action]').forEach(function(button) {
            button.addEventListener('click', function(event) {
                event.preventDefault()
                event.stopPropagation()
                submit(button.dataset.adminAction, button)
            })
        })
    }

    function updateActionControlVisibility() {
        const selectAcross = document.querySelector('div.actions input.select-across')?.value === '1'
        const checked = selectAcross
            ? Number(document.querySelector('.action-summary')?.dataset.resultCount || 0)
            : document.querySelectorAll('#changelist-form input.action-select:checked').length
        document.querySelectorAll('.action-buttons, [data-show-selected]').forEach(function(el) {
            el.hidden = checked === 0
        })
        fitToolbar()
        if (!checked) document.querySelectorAll('[data-reset-selection]').forEach(function(el) { el.value = el.dataset.resetSelection })
        if (!checked) document.querySelectorAll('.action-buttons [aria-expanded="true"]').forEach(function(el) { el.setAttribute('aria-expanded', 'false') })
    }
    function compactCount(count) {
        if (count < 1000) return String(count)
        if (count < 10000) return `${Math.ceil(count / 100) / 10}k`
        if (count < 999500) return `${Math.round(count / 1000)}k`
        return `${Math.round(count / 100000) / 10}M`
    }

    function setupActionSummary() {
        document.querySelectorAll('.action-summary').forEach(bindSummary)
    }
    function bindSummary(summary) {
        if (summary.dataset.summaryReady) return
        summary.dataset.summaryReady = '1'
        const selectedCount = summary.querySelector('.action-selected-count')
        const selectedCurrent = summary.querySelector('.action-selected-current')
        const pageSelect = summary.querySelector('.action-page-select')
        const counter = summary.querySelector('.action-counter')
        const formatter = new Intl.NumberFormat()
        const selectAllParam = summary.dataset.selectAllParam
        const mobileButton = summary.querySelector('[data-mobile-count]')?.closest('button')
        const mobileMenu = mobileButton?.popoverTargetElement
        mobileMenu?.addEventListener('toggle', event => {
            mobileButton.setAttribute('aria-expanded', String(event.newState === 'open'))
        })
        const getSelectedCount = function() {
            const selectAcross = document.querySelector('div.actions input.select-across')?.value === '1'
            if (selectAcross) {
                return Number(summary.dataset.resultCount || 0)
            }
            return document.querySelectorAll('#changelist-form input.action-select:checked').length
        }
        const selectCurrentResultsWithDjango = function() {
            const allToggle = document.getElementById('action-toggle')
            const questionLink = summary.querySelector('.question a')
            const selectAcross = document.querySelector('div.actions input.select-across')
            const pageCount = Number(summary.dataset.pageCount || 0)
            const resultCount = Number(summary.dataset.resultCount || pageCount)

            if (allToggle) {
                if (!allToggle.checked) {
                    allToggle.click()
                }
                if (questionLink && resultCount > pageCount) {
                    questionLink.click()
                }
                if (selectAcross) selectAcross.value = '1'
                return true
            }

            document.querySelectorAll('#changelist-form input.action-select').forEach(function(checkbox) {
                if (!checkbox.checked) {
                    checkbox.checked = true
                    checkbox.dispatchEvent(new Event('change', { bubbles: true }))
                }
                const card = checkbox.closest('.card')
                if (card) {
                    card.classList.add('selected-card')
                }
            })
            if (selectAcross) {
                selectAcross.value = '1'
            }
            return false
        }
        const selectCurrentPageWithDjango = function() {
            const allToggle = document.getElementById('action-toggle')

            if (allToggle) {
                if (!allToggle.checked) {
                    allToggle.click()
                }
                return true
            }

            const selectAcross = document.querySelector('div.actions input.select-across')
            if (selectAcross) selectAcross.value = '0'
            document.querySelectorAll('#changelist-form input.action-select').forEach(function(checkbox) {
                if (!checkbox.checked) {
                    checkbox.checked = true
                    checkbox.dispatchEvent(new Event('change', { bubbles: true }))
                }
                const card = checkbox.closest('.card')
                if (card) {
                    card.classList.add('selected-card')
                }
            })
            return false
        }
        const selectAllRowsWithDjango = function() {
            const resultCount = Number(summary.dataset.resultCount || 0)
            const fullResultCount = Number(summary.dataset.fullResultCount || resultCount)
            if (fullResultCount > resultCount) {
            // Django rejects unknown query parameters. Only carry a selection through
            // a filter reset if the host changelist handles that parameter.
            if (!selectAllParam) {
                window.location.search = '?'
                return
            }
                const url = new URL(window.location.href)
                url.search = '?' + selectAllParam + '=1'
                window.location.href = url.toString()
                return
            }
            selectCurrentResultsWithDjango()
        }
        const update = function() {
            if (!counter) return
            const selectAcross = document.querySelector('div.actions input.select-across')?.value === '1'
            const selected = getSelectedCount()
            const pageCount = Number(summary.dataset.pageCount || 0)
            const selectedLimit = selectAcross ? Number(summary.dataset.resultCount || pageCount) : pageCount
            if (selectedCurrent && pageSelect) {
                selectedCurrent.textContent = selectAcross && summary.dataset.countExact === 'false' ? 'All' : formatter.format(selected)
                pageSelect.textContent = selectAcross && summary.dataset.countExact === 'false' ? 'matching' : formatter.format(selectedLimit)
            } else if (selectedCount) {
                selectedCount.textContent = formatter.format(selected) + ' / ' + formatter.format(selectedLimit) + ' selected'
            }
            summary.classList.toggle('action-summary-has-selection', selected > 0)
            summary.classList.toggle('action-summary-select-across', selectAcross)
            const totalCount = summary.querySelector('.action-total-count')
            if (totalCount) {
                totalCount.hidden = false
            }
            if (mobileMenu) {
                // Cached totals and streaming lower bounds are presentation only.
                // select_across remains Django's authority for selecting unseen rows.
                const matches = Number(summary.dataset.displayCount || summary.dataset.resultCount || 0)
                const exact = summary.dataset.countExact === 'true'
                const all = selectAcross || (exact && selected > 0 && selected === Number(summary.dataset.resultCount))
                mobileButton.classList.toggle('has-selection', selected > 0)
                mobileButton.classList.toggle('all-selected', all)
                mobileButton.querySelector('[data-mobile-count]').textContent =
                    (selected && !all ? compactCount(selected) + '/' : '') + compactCount(matches)
                const qualifier = exact ? '' : summary.dataset.countCached === 'true' ? 'approximately ' : 'at least '
                const description = `${qualifier}${formatter.format(matches)} matches`
                mobileButton.setAttribute('aria-label', `${all ? 'All matches selected; ' : selected ? formatter.format(selected) + ' selected; ' : ''}${description}. ${selectedCount ? 'Selection and filters' : 'Filters'}`)
                mobileButton.title = mobileButton.getAttribute('aria-label')
                if (!selectedCount) return
                mobileMenu.querySelector('[data-selection="none"]').hidden = !selected && !selectAcross
                mobileMenu.querySelector('[data-select-matches]').textContent = `Select all ${formatter.format(matches)} matches`
                mobileMenu.querySelector('[data-select-page]').textContent = `Select all ${formatter.format(pageCount)} on this page only`
                mobileMenu.querySelector('[data-selection="matches"]').disabled = !matches
                mobileMenu.querySelector('[data-selection="page"]').disabled = !pageCount
            }
            updateActionControlVisibility()
        }
        mobileMenu?.addEventListener('click', function(event) {
            const item = event.target.closest('[data-selection]')
            if (!item) return
            event.preventDefault()
            const command = item.dataset.selection
            if (command === 'none' || command === 'page') {
                // Going from all matches to this page must clear select_across even
                // when every visible checkbox was already checked. Use Django's
                // clear link first so its counter and lastChecked state stay in sync.
                if (document.getElementById('action-toggle')) summary.querySelector('.clear a')?.click()
                const across = document.querySelector('div.actions input.select-across')
                if (across) across.value = '0'
                document.querySelectorAll('#changelist-form input.action-select:checked').forEach(box => {
                    box.checked = false
                    box.dispatchEvent(new Event('change', {bubbles: true}))
                    box.closest('.card')?.classList.remove('selected-card')
                })
                const toggle = document.getElementById('action-toggle')
                if (toggle) toggle.checked = false
                if (command === 'page') selectCurrentPageWithDjango()
            } else if (command === 'matches') {
                selectCurrentResultsWithDjango()
            } else if (command === 'filters') {
                if (document.body.classList.contains('filters-collapsed')) document.getElementById('changelist-toolbar-filter-toggle')?.click()
            } else if (command === 'reset') {
                const url = new URL(location.href)
                // Keep presentation choices; remove search, scopes and pagination.
                url.hash = ''
                const keep = new Set((summary.dataset.preserveParams || 'o ot').split(' '))
                // oxlint-disable-next-line no-useless-spread -- Deleting keys during live iteration would skip following parameters.
                for (const key of [...url.searchParams.keys()]) if (!keep.has(key)) url.searchParams.delete(key)
                location.assign(url.href)
            }
            mobileMenu.hidePopover()
            update()
        })
        new MutationObserver(update).observe(counter, { childList: true, characterData: true, subtree: true })
        document.querySelector('#changelist-form')?.addEventListener('change', function() {
            window.setTimeout(update, 0)
        })
        summary.addEventListener('click', function(event) {
            const pageSelect = event.target.closest('.action-page-select')
            const explicitSelectAll = event.target.closest('.action-total-select, .action-total-count .question a')
            const totalReset = event.target.closest('.action-total-reset')
            if (pageSelect || explicitSelectAll || (totalReset && getSelectedCount() === 0)) {
                event.preventDefault()
                if (pageSelect) {
                    selectCurrentPageWithDjango()
                } else if (totalReset) {
                    selectAllRowsWithDjango()
                } else {
                    selectCurrentResultsWithDjango()
                }
            }
            window.setTimeout(update, 0)
        })
        if (selectAllParam && new URLSearchParams(window.location.search).get(selectAllParam) === '1') {
            const cleanUrl = new URL(window.location.href)
            cleanUrl.searchParams.delete(selectAllParam)
            window.history.replaceState(null, '', cleanUrl.toString())
            window.setTimeout(function() {
                selectAllRowsWithDjango()
                update()
            }, 0)
        }
        update()
    }

    function submitEmbeddedChangelistSearch(search) {
        const params = new URLSearchParams(window.location.search)
        search.querySelectorAll('[name]').forEach(function(input) {
            const value = (input.value || '').trim()
            if (value) {
                params.set(input.name, value)
            } else {
                params.delete(input.name)
            }
        })
        params.delete('p')
        const query = params.toString()
        window.location.href = window.location.pathname + (query ? '?' + query : '') + window.location.hash
    }
    function setupEmbeddedChangelistSearch() {
        document.querySelectorAll('#changelist-search[data-embedded-search="1"]').forEach(function(search) {
            if (search.dataset.searchReady) return
            search.dataset.searchReady = '1'
            search.querySelector('.changelist-search-submit')?.addEventListener('click', function() {
                submitEmbeddedChangelistSearch(search)
            })
            search.querySelector('#searchbar')?.addEventListener('keydown', function(event) {
                if (event.key === 'Enter') {
                    event.preventDefault()
                    submitEmbeddedChangelistSearch(search)
                }
            })
        })
    }

    function fitToolbar() {
        document.querySelectorAll('.actions-top .action-buttons[data-mobile-icons]').forEach(fitMobileActions)
    }

    // Count the actual controls, including those inside groups. The count
    // badge and optional view switcher also consume space, so viewport width
    // alone cannot tell us whether the search field will still be usable.
    function fitMobileActions(buttons) {
        const search = buttons.closest('#changelist')?.querySelector('#changelist-search')
        if (!search) return
        const mobile = !buttons.hidden && matchMedia('(max-width: 767px)').matches
        const items = buttons.querySelectorAll(':scope > :not([role="group"], [hidden]), :scope > [role="group"] > :not([hidden])')
        // A popover can reuse the actual form buttons. Groups and native
        // selectors already open their own menus, so give those a second
        // row when the toolbar has more than three actions.
        const crowded = items.length > 3
        const menu = mobile && crowded && !buttons.querySelector(':scope > :not(button)')
        buttons.previousElementSibling.hidden = !menu
        buttons.toggleAttribute('popover', menu)
        if (!mobile || crowded) {
            buttons.removeAttribute('data-inline')
            return
        }
        const style = getComputedStyle(buttons)
        const gap = parseFloat(style.getPropertyValue('--tool-gap'))
        const size = parseFloat(style.getPropertyValue('--tool-height'))
        // Add back the width already occupied inline so moving the buttons
        // does not reverse the decision on the next resize.
        const available = search.offsetWidth + (buttons.hasAttribute('data-inline') ? buttons.offsetWidth + 2 * gap : 0)
        buttons.toggleAttribute('data-inline', available >= 148 + items.length * (size + gap) + gap)
    }

    // Streamed results replace the action form independently of search. Bind
    // only the new controls so one selection can never trigger two POSTs.
    function initialize(submit = submitAction) {
        initFilters()
        document.querySelectorAll('.action-buttons').forEach(buttons => {
            const container = buttons.closest('.actions')
            if (container.dataset.actionsReady) return
            container.dataset.actionsReady = '1'
            bindActionButtons(container, (action, control) => submit(container, action, control))
            if (!container.querySelector('.action-summary')) {
                container.closest('form').addEventListener('change', updateActionControlVisibility)
            }
        })
        setupActionSummary()
        setupEmbeddedChangelistSearch()
        updateActionControlVisibility()
    }

    window.djangoAdminChangeList = {
        initialize,
        initFilters, submitAction, bindActionButtons, setupActionSummary, updateActionControlVisibility,
        submitEmbeddedChangelistSearch, setupEmbeddedChangelistSearch, compactCount
    }
    initFilters()
    window.addEventListener('resize', fitToolbar)
    window.addEventListener('pageshow', updateActionControlVisibility)
}
