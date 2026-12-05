# Accessibility

TunnelScout is a desktop tool for finding working VPN routes, often used by people on networks
where nothing else works. That makes reachability a feature, not a checkbox. This page records what
works today, what does not, and how to report a barrier.

## Keyboard

Every action that matters has a key, and the shortcuts are matched by key code rather than by
character, so they work on **Persian, Russian and any other layout** - not just Latin ones.

| Shortcut | Action |
|---|---|
| `Ctrl+Enter` / `F5` | Start a run |
| `Esc` | Stop the current run |
| `Ctrl+E` | Export results to CSV |
| `Ctrl+S` | Save the current settings as a profile |
| `Ctrl+L` | Open the server picker |
| `Ctrl+B` | Toggle the sidebar |
| `Ctrl+F` | Focus the search box |
| `Ctrl+A` | Select all rows in the table you are looking at |

`Ctrl+A` and `Ctrl+F` deliberately step aside when the search box or the log has the keyboard
focus, so they still mean "select my text" there.

## Screen readers

**This is the honest limitation.** The UI is built on CustomTkinter, which draws its own widgets
on a Tk canvas. Screen readers see very little of it: labels and buttons often expose no accessible
name, and the tree views expose rows but not reliably their column headers.

What helps in practice:

- Every status is conveyed by **text, not only colour**. A route reads `Connected`, `Timed out`,
  `Dropped` or `VPN stuck`; the coloured dot is redundant with that word.
- Failures carry a reason in the log (`Timed out on wireguard:443 — Handshake blocked`) and in the
  CSV export, so the information is reachable without reading the table at all.
- **Export CSV** (`Ctrl+E`) and the **Support report** button produce plain text you can hand to a
  screen reader, a text editor, or a colleague.
- The keyboard-only path works: pick servers, start a run, read the exported CSV. No step requires
  a mouse.

If a screen reader is part of your workflow, running from source
(`python main.py`) gives you the same UI; there is no better-accessibility build today.

## Right-to-left and languages

- Three languages ship: **English**, **Farsi** and **Russian**. The first launch follows the Windows
  display language; you can switch at the bottom of the sidebar.
- Farsi is fully right-to-left: layout, column order, and text are mirrored, and Latin fragments
  (server names, `protocol:port`) are kept in reading order inside the mirrored text.
- Numbers follow the interface language, so Farsi shows Persian digits.
- Changing language mid-run is refused with a message rather than corrupting a run in progress.

## Colour and contrast

- Status is never colour-only. Every dot is paired with a word.
- The default palette is a dark theme. **High contrast** (Options, next to the language switch)
  replaces it with a black background and a bright foreground; body and secondary text both clear
  WCAG AAA against it, and the accent and status colours stay readable. The choice is saved and
  applied by relaunching, the same way changing the language works, so it cannot silently kill a
  run in progress.
- There is still no light theme.
- Ping, loss, and status columns use both a number and a colour, so a colour-vision deficiency does
  not remove the information.

## Known limitations

1. **CustomTkinter and screen readers** - described above; the largest real barrier.
2. **High contrast is a palette, not the system setting.** The window respects system scaling
   (DPI) and the switch above gives a high-contrast palette, but the OS-level contrast preference is
   not read automatically.
3. **No full keyboard navigation of the tree views.** Arrow keys move within a table once it has
   focus, but tab order does not reach every control in a predictable sequence.
4. **Tooltips appear on focus as well as hover.** Tab to a control and its hint appears; leaving it
   or pressing Escape dismisses it. They are still not announced by a screen reader - see (1) - but
   they are no longer mouse-only.
5. **Animations cannot be disabled.** The progress bar and toast timing are fixed.

## Reporting a barrier

If something here blocks you, please open an issue:

- What you were trying to do
- What you use (screen reader and version, OS, display scaling, keyboard layout)
- What happened instead

Accessibility reports are treated as bugs, not feature requests. If the fix is small it will land in
the next patch release; if it needs a different UI toolkit it will be discussed openly in the issue
rather than quietly dropped.
