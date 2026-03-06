# Agent Plan 10 — Sidebar Sparklines + Accessibility Fixes

**Priority:** 10 / 10
**Investigator:** CI #7 — The Visual Auditor
**Estimated Complexity:** Medium
**Files to Create:** None
**Files to Modify:** `src/ui/styles.css`, `src/ui/index.html`, `src/ui/app.js`

---

## Mission

Replace the static `.run-pill` in the sidebar with a tiny inline SVG sparkline showing pass-rate trajectory, fix layout bugs and accessibility gaps, and clean up CSS code smells. Turn the sidebar from a flat list into a scannable visual dashboard.

---

## Context & Motivation

### Bugs Found by CI #7
1. **1px layout shift** on active run row (border: none -> 1px solid)
2. **Double spacing** — `gap: 2px` + `margin-bottom: 2px` = 4px
3. **No `prefers-reduced-motion`** despite being listed as implemented
4. **Toolbar overflow** on narrow viewports
5. **Incorrect ARIA** — `role="banner"` inside `<main>` (should be `"toolbar"`)
6. **No focus styles** on buttons or interactive elements
7. **No focus trap** on modal dialogs
8. 6 `!important` declarations overriding `.mac-input`
9. 3 unused CSS custom properties
10. Undefined CSS class `secondary-line`
11. 10 inline styles that should be CSS classes
12. Comparison overlay has no enter/exit animation

---

## Implementation Plan

### Step 1: Fix Layout Shift on Active Run Row

**In `src/ui/styles.css`, modify `.run-row` (~line 192):**

```css
/* BEFORE: */
/* .run-row { border: none; } */
/* .run-row.active { border: 1px solid rgba(128, 128, 255, 0.3); } */

/* AFTER: Reserve space with transparent border */
.run-row {
    border: 1px solid transparent;
    /* ... rest unchanged ... */
}

.run-row.active {
    border-color: rgba(128, 128, 255, 0.3);
}
```

### Step 2: Fix Double Spacing

**In `src/ui/styles.css`, remove duplicate spacing (~line 161 and 198):**

```css
/* Keep gap on .run-list, remove margin-bottom from .run-row */
.run-list {
    gap: 2px;
    /* ... */
}

.run-row {
    /* REMOVE: margin-bottom: 2px; */
}
```

### Step 3: Add `prefers-reduced-motion`

**In `src/ui/styles.css`, add at the end:**

```css
@media (prefers-reduced-motion: reduce) {
    .orb,
    .orb-2,
    .orb-3 {
        animation: none !important;
    }

    .pulse-dot,
    .heartbeat-pulse {
        animation: none !important;
        opacity: 1;
    }

    * {
        transition-duration: 0.01ms !important;
        animation-duration: 0.01ms !important;
    }
}
```

### Step 4: Fix Toolbar Overflow

**In `src/ui/styles.css`, modify `.main-toolbar` (~line 275):**

```css
.main-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 16px;
    flex-wrap: wrap;  /* Allow wrapping on narrow viewports */
    overflow: hidden;
}

@media (max-width: 900px) {
    .main-toolbar {
        gap: 4px;
        padding: 6px 10px;
    }
}
```

### Step 5: Fix ARIA Landmarks

**In `src/ui/index.html`:**

```html
<!-- BEFORE: -->
<!-- <div class="main-toolbar" role="banner"> -->

<!-- AFTER: -->
<div class="main-toolbar" role="toolbar" aria-label="Run actions">
```

### Step 6: Add Focus Styles

**In `src/ui/styles.css`, add global focus-visible styles:**

```css
/* Focus styles for keyboard navigation */
.mac-btn:focus-visible,
.mac-icon-btn:focus-visible,
.run-row:focus-visible,
.type-card:focus-visible,
.export-option:focus-visible,
.diff-filter-btn:focus-visible,
.cron-preset-btn:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
}

/* Subtle focus ring for dark theme */
button:focus-visible,
[role="button"]:focus-visible,
a:focus-visible {
    outline: 2px solid rgba(128, 128, 255, 0.6);
    outline-offset: 2px;
}

/* Remove default outline since we're providing our own */
button:focus:not(:focus-visible),
[role="button"]:focus:not(:focus-visible) {
    outline: none;
}
```

### Step 7: Add Focus Trap to Modals

**In `src/ui/app.js`, create a reusable focus trap:**

```javascript
function trapFocus(element) {
    const focusable = element.querySelectorAll(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    function handleTab(e) {
        if (e.key !== 'Tab') return;

        if (e.shiftKey) {
            if (document.activeElement === first) {
                e.preventDefault();
                last.focus();
            }
        } else {
            if (document.activeElement === last) {
                e.preventDefault();
                first.focus();
            }
        }
    }

    element.addEventListener('keydown', handleTab);
    first?.focus();

    return () => element.removeEventListener('keydown', handleTab);
}
```

Apply to all modal open functions:
```javascript
function openModal(modalEl) {
    modalEl.classList.add('active');
    modalEl.classList.remove('hidden');
    state._focusTrapCleanup = trapFocus(modalEl);
}

function closeModal(modalEl) {
    modalEl.classList.remove('active');
    modalEl.classList.add('hidden');
    if (state._focusTrapCleanup) {
        state._focusTrapCleanup();
        state._focusTrapCleanup = null;
    }
}
```

### Step 8: Remove `!important` Overrides

**In `src/ui/styles.css`:**

Replace `.search-input` overrides with higher-specificity selector:

```css
/* BEFORE: */
/* .search-input { border: none !important; background: none !important; ... } */

/* AFTER: */
.search-wrap .search-input.mac-input {
    border: none;
    background: none;
    box-shadow: none;
    padding: 0;
    height: auto;
}

.search-wrap .search-input.mac-input:focus {
    box-shadow: none;
}
```

Same pattern for `.leaderboard-suite-filter`.

### Step 9: Clean Up Unused CSS

**In `src/ui/styles.css`:**

Remove unused custom properties:
```css
/* REMOVE these from :root: */
/* --bg-bottom: ... */
/* --sidebar-surface: ... */
/* --stroke-focus: ... */
```

Remove `.orb-3` duplicate properties (keep only `opacity` and `animation` overrides).

### Step 10: Extract Inline Styles to CSS Classes

**In `src/ui/styles.css`, add:**

```css
.empty-state-text {
    color: var(--text-tertiary);
    font-size: 13px;
    text-align: center;
    padding: 20px;
}

.two-column-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
}

.sidebar-toolbar-group {
    display: flex;
    align-items: center;
    gap: 4px;
}
```

**In `src/ui/index.html`, replace inline styles:**
```html
<!-- BEFORE: <p style="color:var(--text-tertiary);font-size:13px;text-align:center;padding:20px;"> -->
<!-- AFTER: <p class="empty-state-text"> -->
```

### Step 11: Add Comparison Overlay Animation

**In `src/ui/styles.css`:**

```css
.comparison-overlay {
    /* ... existing styles ... */
    opacity: 0;
    transition: opacity 0.2s ease;
    pointer-events: none;
}

.comparison-overlay.active {
    opacity: 1;
    pointer-events: auto;
}

/* Replace .hidden toggle with .active toggle in JS */
```

### Step 12: Sidebar Sparklines

**In `src/ui/app.js`, add sparkline to run rows:**

```javascript
function renderSidebarSparkline(run) {
    // Need pass_rate_history from the API (provided by Plan 07)
    const history = run.pass_rate_history;
    if (!history || history.length < 2) return '';

    const w = 48, h = 14;
    const rates = history.map(h => h.pass_rate);
    const min = Math.min(...rates);
    const max = Math.max(...rates);
    const range = max - min || 0.01;

    const pts = rates.map((v, i) => {
        const x = (i / (rates.length - 1)) * w;
        const y = h - ((v - min) / range) * h;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');

    const improving = rates[rates.length - 1] >= rates[0];
    const color = improving ? 'var(--positive)' : 'var(--highlight)';

    return `<svg width="${w}" height="${h}" class="sidebar-sparkline" aria-hidden="true">
        <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.2" stroke-linecap="round"/>
    </svg>`;
}
```

In `renderRunRows()`, insert the sparkline next to or replacing the status pill:

```javascript
// After the run pill element
const sparkline = renderSidebarSparkline(run);
if (sparkline) {
    metaEl.insertAdjacentHTML('beforeend', sparkline);
}
```

**In `src/ui/styles.css`:**

```css
.sidebar-sparkline {
    display: inline-block;
    vertical-align: middle;
    margin-left: 6px;
    opacity: 0.8;
}

.run-row:hover .sidebar-sparkline,
.run-row.active .sidebar-sparkline {
    opacity: 1;
}
```

### Step 13: Add `aria-live` to Toast

**In `src/ui/app.js`, modify `showToast()` (~line 224):**

```javascript
function showToast(message) {
    // ... existing code ...
    toast.setAttribute('role', 'alert');
    toast.setAttribute('aria-live', 'polite');
    // ... rest unchanged ...
}
```

### Step 14: Add More Responsive Breakpoints

**In `src/ui/styles.css`:**

```css
/* Tablet */
@media (max-width: 768px) {
    .heatmap-summary { flex-direction: column; }
    .comparison-content { grid-template-columns: 1fr; }
}

/* Large monitors */
@media (min-width: 1400px) {
    .content-scroll { max-width: 1200px; margin: 0 auto; }
}
```

---

## Bugs Fixed by This Plan

| Source | Finding | Fix |
|--------|---------|-----|
| CI #7, #1 | 1px layout shift | Transparent border default |
| CI #7, #2 | Double spacing | Remove redundant `margin-bottom` |
| CI #7, #4 | No `prefers-reduced-motion` | Added comprehensive rule |
| CI #7, #5 | Toolbar overflow | `flex-wrap` |
| CI #7, #6 | Incorrect ARIA landmark | `role="toolbar"` |
| CI #7, #7 | No focus styles | `:focus-visible` rules |
| CI #7, #8 | No focus trap on modals | `trapFocus()` utility |
| CI #7, #10 | `!important` overuse | Higher-specificity selectors |
| CI #7, #11 | Unused CSS custom properties | Removed |
| CI #7, #13 | Inline styles | Extracted to CSS classes |
| CI #7, #16 | No comparison animation | CSS transition |
| CI #7, #17 | Single breakpoint | Added 768px and 1400px |
| CI #6, #18 | No `aria-live` on toasts | Added role and aria-live |

---

## Success Criteria

- [ ] No layout shift when selecting/deselecting runs (verify with Layout Shift DevTools)
- [ ] Run row spacing is exactly 2px (not 4px)
- [ ] All animations respect `prefers-reduced-motion: reduce`
- [ ] Toolbar wraps gracefully at 900px
- [ ] Tab key navigates through all interactive elements with visible focus ring
- [ ] Focus trapped inside open modals
- [ ] No `!important` except in `.hidden` utility and reduced-motion override
- [ ] Sparklines appear on runs with 2+ historical data points
- [ ] Screen readers announce toast notifications
- [ ] Comparison overlay has enter/exit fade animation
