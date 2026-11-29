/* Presentation-only enhancements. Page controllers keep data and popup ownership. */
(() => {
  'use strict';

  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const menuSelector = '#compare-picker, .pw-date-settings, details[data-ui-menu]';
  const surfaceSelector = [
    'dialog', 'details', '.guide-modal', '.pw-picker-panel',
    '.ui-floating-surface', '#anchor-more-menu', '.sidebar-section-items',
    '#main-table-region', '#prism-table-region', '#anchor-table-region'
  ].join(',');
  const focusableSelector = 'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable="true"]';
  const states = new WeakMap();
  const menus = new Set();
  const animationTimers = new WeakMap();
  let lastActivation = null;
  let lastFocused = document.activeElement;

  function element(target) {
    return target instanceof Element ? target : null;
  }

  function canFocus(target) {
    return target instanceof HTMLElement && target.isConnected && !target.matches(':disabled') &&
      !target.closest('[hidden],[inert],.hidden') && target.getClientRects().length > 0;
  }

  function focus(target) {
    if (canFocus(target) && document.activeElement !== target) target.focus({preventScroll: true});
  }

  function recentActivation() {
    return lastActivation && performance.now() - lastActivation.time < 5000;
  }

  function clearEntry(target) {
    if (!target) return;
    clearTimeout(animationTimers.get(target));
    animationTimers.delete(target);
    target.classList.remove('ui-surface-enter');
  }

  function enter(target) {
    if (!target || reducedMotion.matches || !recentActivation()) return;
    clearEntry(target);
    target.classList.add('ui-surface-enter');
    // The surface is usable immediately; cleanup never gates input or dismissal.
    animationTimers.set(target, setTimeout(() => clearEntry(target), 260));
  }

  function contents(surface) {
    if (surface.matches('.guide-modal')) return [surface.querySelector('.guide-dialog') || surface];
    if (surface.matches('details')) return [...surface.children].filter(child => child.tagName !== 'SUMMARY');
    return [surface];
  }

  function isOpen(surface) {
    if (surface.hidden || surface.classList.contains('hidden')) return false;
    if (surface.matches('dialog,details')) return surface.open;
    if (surface.hasAttribute('popover')) return surface.matches(':popover-open');
    return true;
  }

  function rememberOpener(dialog, state) {
    const active = document.activeElement;
    const activated = recentActivation() ? lastActivation.control : null;
    state.opener = active && active !== document.body && !dialog.contains(active) ? active :
      activated && !dialog.contains(activated) ? activated :
      lastFocused && !dialog.contains(lastFocused) ? lastFocused : null;
  }

  function syncSurface(surface) {
    const state = states.get(surface);
    if (!state) return;
    const open = isOpen(surface);
    if (open === state.open) return;
    state.open = open;
    if (open) {
      if (surface.matches('dialog') && !state.opener) rememberOpener(surface, state);
      contents(surface).forEach(enter);
    } else {
      contents(surface).forEach(clearEntry);
    }
  }

  const surfaceObserver = new MutationObserver(records => {
    new Set(records.map(record => record.target)).forEach(syncSurface);
  });

  function register(surface) {
    if (surface.matches(menuSelector)) menus.add(surface);
    if (states.has(surface)) return;
    // Initial DOM state is deliberately quiet, including initially open disclosures.
    states.set(surface, {open: isOpen(surface), opener: null});
    surfaceObserver.observe(surface, {attributes: true, attributeFilter: ['open', 'hidden', 'class']});
  }

  function discover(root) {
    if (!(root instanceof HTMLElement)) return; // Ignore SVG chart mutations.
    if (root.matches(surfaceSelector)) register(root);
    if (root.childElementCount) root.querySelectorAll(surfaceSelector).forEach(register);
  }

  function summary(menu) {
    return [...menu.children].find(child => child.tagName === 'SUMMARY');
  }

  function closeMenu(menu, restoreFocus = false) {
    menu.open = false;
    if (restoreFocus) focus(summary(menu));
  }

  function modalContains(target) {
    return Boolean(target?.closest('dialog[open],.guide-modal:not(.hidden):not([hidden])'));
  }

  function init() {
    discover(document.body);
    // Scan added subtrees only; data and chart redraws never rescan the document.
    new MutationObserver(records => {
      for (const record of records) {
        record.addedNodes.forEach(discover);
        if (record.removedNodes.length) {
          for (const menu of menus) if (!menu.isConnected) menus.delete(menu);
        }
      }
    }).observe(document.body, {childList: true, subtree: true});

    document.addEventListener('click', event => {
      if (!event.isTrusted) return;
      const target = element(event.target);
      lastActivation = {time: performance.now(), control: target?.closest(focusableSelector) || target};
    }, true);
    document.addEventListener('keydown', event => {
      if (!event.isTrusted || event.isComposing || event.ctrlKey || event.altKey || event.metaKey) return;
      if (['Enter', ' ', 'Tab', 'ArrowDown', 'ArrowUp'].includes(event.key)) {
        lastActivation = {time: performance.now(), control: element(event.target)};
      }
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      const target = element(event.target);
      const menu = target?.closest(menuSelector);
      // Date settings already own Escape locally. Native selects retain their keys.
      if (!menu?.open || menu.matches('.pw-date-settings') || target.closest('select') || modalContains(target)) return;
      event.preventDefault();
      event.stopPropagation();
      closeMenu(menu, true);
    }, true);

    document.addEventListener('focusin', event => {
      const target = element(event.target);
      const dialog = target?.closest('dialog[open]');
      const state = dialog && states.get(dialog);
      // Fallback for browsers without dialog beforetoggle; do not move focus in.
      if (state && !state.opener) rememberOpener(dialog, state);
      lastFocused = target;
    });

    document.addEventListener('beforetoggle', event => {
      const dialog = element(event.target);
      if (!dialog?.matches('dialog') || event.newState !== 'open') return;
      register(dialog);
      rememberOpener(dialog, states.get(dialog));
    }, true);
    document.addEventListener('close', event => {
      const dialog = element(event.target);
      if (!dialog?.matches('dialog')) return;
      const state = states.get(dialog);
      const opener = state?.opener;
      if (state) state.opener = null;
      queueMicrotask(() => {
        if (dialog.open || document.querySelector('dialog[open],.guide-modal:not(.hidden):not([hidden])')) return;
        const active = document.activeElement;
        // Respect native restoration and any explicit focus chosen by the page.
        if (active === document.body || !active || dialog.contains(active)) focus(opener);
      });
    }, true);

    document.addEventListener('pointerdown', event => {
      const target = element(event.target);
      for (const menu of menus) {
        if (!menu.open || menu.contains(target) || modalContains(target)) continue;
        const active = document.activeElement;
        const restore = menu.contains(active) && !target?.closest(focusableSelector);
        // Existing compare/date controllers close on this event; this also covers
        // explicit data-ui-menu disclosures without their own controller.
        queueMicrotask(() => { if (menu.open) closeMenu(menu); });
        if (restore) requestAnimationFrame(() => {
          if (!menu.open && (document.activeElement === active || document.activeElement === document.body)) focus(summary(menu));
        });
      }
    }, true);
    document.addEventListener('focusout', event => {
      const menu = element(event.target)?.closest(menuSelector);
      if (!menu?.open || menu.contains(event.relatedTarget)) return;
      // Wait for the destination; never pull focus back from another control.
      requestAnimationFrame(() => {
        if (menu.open && !menu.contains(document.activeElement)) closeMenu(menu);
      });
    });

    // A native toggle does not bubble. Attribute observation also covers script
    // changes, while existing guide traps and popup positioning remain untouched.
    document.addEventListener('toggle', event => {
      if (element(event.target)?.matches('details,dialog')) syncSurface(event.target);
    }, true);
    reducedMotion.addEventListener('change', event => {
      if (event.matches) document.querySelectorAll('.ui-surface-enter').forEach(clearEntry);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once: true});
  else init();
})();
