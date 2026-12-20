# Accessibility (v2.0.0 — PySide6 / Qt6)

TunnelScout is a desktop tool for finding working VPN routes, often used on networks where nothing
else works. With **v2.0.0**, the interface has been rewritten from the ground up on **PySide6 (Qt6)**
to remove CustomTkinter's canvas-widget barriers and deliver native OS accessibility, shaping, and
keyboard control.

## Screen readers & native widgets

- Built on standard Qt6 widgets (`QTableView`, `QTreeView`, `QPushButton`, `QCheckBox`, `QComboBox`,
  `QTabWidget`) rather than custom canvas drawings.
- Interactive controls expose explicit `accessibleName` and `accessibleDescription` metadata and
  standard Qt accessibility roles (`QAccessible`) across Windows UI Automation, Linux AT-SPI, and
  macOS NSAccessibility.
- Every status is conveyed by **text and shape, never colour alone** (`Connected`, `Timed out`,
  `Dropped`, `VPN stuck`), paired with coloured indicators and failure reasons.

## Keyboard navigation

Every primary action has a layout-independent shortcut matched by physical Qt key codes so it works
identically on **English, Persian, and Russian** keyboard layouts:

| Shortcut | Action |
|---|---|
| `Ctrl+Enter` / `F5` | Start a run |
| `Esc` | Stop the current run |
| `Ctrl+E` | Export results to CSV |
| `Ctrl+S` | Save the current settings as a profile |
| `Ctrl+L` | Open the server picker |
| `Ctrl+B` | Toggle the sidebar |
| `Ctrl+F` | Focus the search box in the active tab |
| `Ctrl+A` | Select all rows in the active table |
| `Delete` | Unstar selected rows in **★ Starred** |

## Right-to-left (RTL) & typography

- Three languages ship: **English**, **فارسی (RTL)**, and **Русский**, switchable live in-place
  without restarting.
- Qt6 + HarfBuzz renders Arabic/Persian shaping natively on Windows, Linux, and macOS using the
  bundled `Vazirmatn` font family.
- Switching to Farsi applies `Qt.RightToLeft` across windows, headers, tables, and the custom
  `StatusDotDelegate` (placing health dots on the right side of cells), while keeping Latin tokens
  (`stealth:443`, server names) isolated in reading order.

## Contrast & Reduced Motion

- Seven live themes (**Velvet** default, **Dark**, **Light**, **Ocean**, **Emerald**, **Rose**, and
  **High contrast**).
- On Windows, OS High Contrast mode is detected on first launch and selects the **High contrast**
  palette automatically.
- **Reduce animations** in Sidebar → Options disables UI animation overhead for screen readers and
  low-power systems.
