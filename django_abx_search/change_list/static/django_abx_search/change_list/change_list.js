{
    const { bindActionButtons, submitAction, updateActionControlVisibility, setupActionSummary, setupEmbeddedChangelistSearch } = window.djangoAdminChangeList
    document.querySelectorAll('.action-buttons').forEach(function(buttons) {
        const container = buttons.closest('.actions')
        bindActionButtons(container, action => submitAction(container, action))
        // ModelAdmin can disable the selection counter while still allowing actions.
        if (!container.querySelector('.action-summary')) {
            container.closest('form').addEventListener('change', updateActionControlVisibility)
        }
    })
    document.querySelectorAll('.action-count-toggle').forEach(button => {
        button.popoverTargetElement.addEventListener('toggle', event => {
            button.setAttribute('aria-expanded', String(event.newState === 'open'))
        })
    })
    setupActionSummary()
    setupEmbeddedChangelistSearch()
    window.addEventListener('pageshow', updateActionControlVisibility)
}
