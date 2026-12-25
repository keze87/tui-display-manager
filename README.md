# 🖥️ TTY Display Manager

Selector interactivo de sesiones Wayland y X11 para terminal (TTY1) construido con **Textual** y **Rich**, con un bot autónomo de Snake guiado por **pathfinding A\*** sobre laberintos simétricos generados proceduralmente en el fondo.

![Captura de TUI Display Manager](docs/screenshot.svg)

## ✨ Características principales

- **Gestión de sesiones Wayland y X11**: soporta Plasma, LXQt, i3, Sway u otros entornos declarados en JSON.
- **Auto-selección con cuenta regresiva**: inicia la sesión predeterminada automáticamente si no se presiona ninguna tecla.
- **Ciclo de vida de demonios y hooks**: ejecuta comandos de entorno previos y limpia procesos auxiliares al cerrar sesión.
- **Fondo procedural interactivo**: laberinto simétrico en terminal con bot Snake A\*.
- **Configuración portable**: lee `~/.config/carpincho/launcher.json` (o `CARPINCHO_CONFIG_DIR/launcher.json`).

## 🛠️ Stack tecnológico

- Python 3.11+
- Textual & Rich
- `pytest`, `ruff`

## 🚀 Instalación y uso

```bash
pip install -r requirements.txt

# Copiar la configuración de ejemplo
mkdir -p ~/.config/carpincho
cp launcher.example.json ~/.config/carpincho/launcher.json

# Ejecutar en TTY1 (o probar con variables simuladas)
python3 launcher.py
```

## 🧪 Pruebas y calidad

```bash
ruff format --check . && ruff check . && pytest
```

---

## 🤖 Metodología de desarrollo

El código de este proyecto fue generado con asistencia de inteligencia artificial, bajo dirección humana continua en arquitectura, diseño de producto y revisión técnica. No se trata de generación sin control.

---

## 📜 Atribuciones y Licencias de Terceros

Este proyecto se distribuye bajo licencia [MIT](LICENSE).
