# Development Guidelines — TUI Display Manager

## 🎯 Target Platforms & Distribution

- **First-Class Targets**: Linux (`x86_64`), TTY1 Wayland & X11 session startup.

---

## 🧉 Identity & Tone

- User-facing logs and TUI copy embrace an authentic, friendly Argentine tone (_"ojo al piojo"_, _"joyita"_, _"cortala de una"_, _"más manija"_).
- Internal code remains clean, modular, and strongly typed.
- Every script must have a header comment/docstring explaining what it does and how to use it.
- Every comment must be in Argentine Spanish.
- Carpincho-inspired warm amber/stone colorscheme.
- Conventional commits with title AND body in Argentine Spanish (friendly Argentine tone); never add `Co-Authored-By` or AI attribution.

---

## 🏗️ Architecture & Technical Overview

Lightweight TTY1 Wayland/X11 session selector and display manager built with **Textual** and **Rich**.

- **TUI & Session Engine** (`launcher.py`):
  - Procedural symmetrical maze background with an autonomous A* pathfinding snake bot.
  - Reads session definitions and daemon hooks from `~/.config/carpincho/launcher.json` (template in `launcher.example.json`), override via `CARPINCHO_CONFIG_DIR`.
  - Supports countdown auto-selection, environment exports, background daemon lifecycle, and `startx` / Wayland compositor execution.

---

## ✅ Mandatory Verification & Quality Standards

Whenever changes are made to Python code, **always** execute the complete quality suite before finalizing:

1. **Formatting**: `ruff format .`
2. **Linting**: `ruff check .`
3. **Compilation**: `python3 -m compileall -q .`
4. **Testing**: `pytest`
5. **Commit**: After completing and verifying each change, create a conventional commit with both title and body in Argentine Spanish (friendly Argentine tone); never add `Co-Authored-By` or AI attribution.

### Force TDD

Whenever changes are about to be made, first create the tests, make sure they fail, and then start implementing the changes.
