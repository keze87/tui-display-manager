import importlib.util
from pathlib import Path
from unittest.mock import patch

# Dynamically import launcher.py
_script_path = Path(__file__).resolve().parents[1] / "launcher.py"
_spec = importlib.util.spec_from_file_location("tty_display_manager", str(_script_path))
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


# =============================================================================
# 1. Symmetry & Geometry Tests
# =============================================================================


def test_mirror_quadrant():
	points = [(0.1, 0.2), (0.3, 0.4)]

	# No flips
	orig = launcher._mirror_quadrant(points, flip_x=False, flip_y=False)
	assert orig == [(0.1, 0.2), (0.3, 0.4)]

	# Flip X
	fx = launcher._mirror_quadrant(points, flip_x=True, flip_y=False)
	assert fx == [(0.9, 0.2), (0.7, 0.4)]

	# Flip Y
	fy = launcher._mirror_quadrant(points, flip_x=False, flip_y=True)
	assert fy == [(0.1, 0.8), (0.3, 0.6)]

	# Flip both X and Y
	fxy = launcher._mirror_quadrant(points, flip_x=True, flip_y=True)
	assert fxy == [(0.9, 0.8), (0.7, 0.6)]


def test_build_symmetric_walls():
	base = [[(0.1, 0.1), (0.2, 0.2)], [(0.05, 0.05), (0.15, 0.05)]]
	extra = [[(0.5, 0.1), (0.5, 0.9)]]

	result = launcher._build_symmetric_walls(base, extra)
	# 2 base polylines * 4 quadrants = 8 + 1 extra = 9 polylines
	assert len(result) == 9
	assert extra[0] in result


# =============================================================================
# 2. Bresenham Line Rendering Tests
# =============================================================================


def test_line_cells_horizontal():
	cells = launcher.SnakeBackground._line_cells(1, 5, 4, 5)
	assert cells == [(1, 5), (2, 5), (3, 5), (4, 5)]


def test_line_cells_vertical():
	cells = launcher.SnakeBackground._line_cells(2, 1, 2, 4)
	assert cells == [(2, 1), (2, 2), (2, 3), (2, 4)]


def test_line_cells_diagonal():
	cells = launcher.SnakeBackground._line_cells(0, 0, 3, 3)
	assert cells == [(0, 0), (1, 1), (2, 2), (3, 3)]


def test_line_cells_single_point():
	cells = launcher.SnakeBackground._line_cells(4, 7, 4, 7)
	assert cells == [(4, 7)]


# =============================================================================
# 3. Collision & Dialog Masking Tests
# =============================================================================


def test_is_blocked_boundaries():
	widget = launcher.SnakeBackground()
	widget.grid_width = 20
	widget.grid_height = 20
	widget.walls = set()
	widget.dialog_cells = set()

	# In bounds
	assert not widget._is_blocked(10, 10)
	assert not widget._is_blocked(0, 0)
	assert not widget._is_blocked(19, 19)

	# Out of bounds
	assert widget._is_blocked(-1, 5)
	assert widget._is_blocked(5, -1)
	assert widget._is_blocked(20, 5)
	assert widget._is_blocked(5, 20)


def test_is_blocked_walls_and_dialog():
	widget = launcher.SnakeBackground()
	widget.grid_width = 30
	widget.grid_height = 30
	widget.walls = {(5, 5), (5, 6)}
	widget.dialog_cells = {(10, 10), (11, 10)}

	assert widget._is_blocked(5, 5)
	assert widget._is_blocked(5, 6)
	assert widget._is_blocked(10, 10)
	assert widget._is_blocked(11, 10)
	assert not widget._is_blocked(5, 7)
	assert not widget._is_blocked(12, 10)


# =============================================================================
# 4. A* Pathfinding Algorithm Tests
# =============================================================================


def test_find_path_unobstructed():
	widget = launcher.SnakeBackground()
	widget.grid_width = 10
	widget.grid_height = 10
	widget.walls = set()
	widget.dialog_cells = set()

	start = (2, 2)
	target = (2, 5)
	path = widget._find_path(start, target, occupied=set())

	assert path is not None
	assert len(path) == 3
	assert path == [(2, 3), (2, 4), (2, 5)]


def test_find_path_navigates_around_wall():
	widget = launcher.SnakeBackground()
	widget.grid_width = 10
	widget.grid_height = 10
	# Wall blocks direct straight path at (2, 3)
	widget.walls = {(2, 3)}
	widget.dialog_cells = set()

	start = (2, 2)
	target = (2, 4)
	path = widget._find_path(start, target, occupied=set())

	assert path is not None
	# Path must detour around (2, 3)
	assert (2, 3) not in path
	assert path[-1] == target


def test_find_path_unreachable_target():
	widget = launcher.SnakeBackground()
	widget.grid_width = 10
	widget.grid_height = 10
	# Completely box in target (5, 5)
	widget.walls = {(4, 5), (6, 5), (5, 4), (5, 6)}
	widget.dialog_cells = set()

	start = (1, 1)
	target = (5, 5)
	path = widget._find_path(start, target, occupied=set())

	assert path is None


def test_find_path_max_expansions():
	widget = launcher.SnakeBackground()
	widget.grid_width = 50
	widget.grid_height = 50
	widget.walls = set()
	widget.dialog_cells = set()

	start = (0, 0)
	target = (40, 40)
	# Limiting to 5 expansions will fail to find a 80-step path
	path = widget._find_path(start, target, occupied=set(), max_expansions=5)
	assert path is None


# =============================================================================
# 5. Session & Wallpaper Dispatch Tests
# =============================================================================


def test_handle_wallpaper_script(tmp_path):
	script_file = tmp_path / "wallhaven.py"
	script_file.write_text("#!/usr/bin/env python3\n")

	settings = {"wallpaper_script": str(script_file)}
	captured = []

	with patch.object(launcher, "launch_background_process", lambda cmd: captured.append(cmd)):
		launcher.handle_wallpaper("script", settings)
		assert len(captured) == 1
		assert f"sleep 4 && {script_file}" in captured[0]


def test_handle_wallpaper_script_safe(tmp_path):
	script_file = tmp_path / "wallhaven.py"
	script_file.write_text("#!/usr/bin/env python3\n")

	settings = {"wallpaper_script": str(script_file)}
	captured = []

	with patch.object(launcher, "launch_background_process", lambda cmd: captured.append(cmd)):
		launcher.handle_wallpaper("script_safe", settings)
		assert len(captured) == 1
		assert f"{script_file} --safe" in captured[0]


def test_handle_wallpaper_static_image(tmp_path):
	image_file = tmp_path / "wallpaper.png"
	image_file.write_bytes(b"dummy")

	settings = {"static_wallpaper": str(image_file)}
	captured = []

	with patch.object(launcher, "launch_background_process", lambda cmd: captured.append(cmd)):
		launcher.handle_wallpaper("image", settings)
		assert len(captured) == 1
		assert f"plasma-apply-wallpaperimage '{image_file}'" in captured[0]


def test_handle_wallpaper_ignores_empty_or_missing_paths():
	# Si no hay ruta configurada, no debe intentar ejecutar "." (Path("") -> ".")
	captured = []
	with patch.object(launcher, "launch_background_process", lambda cmd: captured.append(cmd)):
		launcher.handle_wallpaper("script", {})
		launcher.handle_wallpaper("script_safe", {"wallpaper_script": "   "})
		launcher.handle_wallpaper("image", {"static_wallpaper": ""})
		assert captured == []


def test_launch_x11_skips_empty_wallpaper_paths(tmp_path):
	# Si no hay script o imagen configurada, el .xinitrc generado no debe invocar "."
	session = {"type": "x11", "wm_command": "i3", "wallpaper": "script"}
	captured_scripts = []

	def fake_execvp(file, args):
		xinit_path = Path(args[1])
		captured_scripts.append(xinit_path.read_text(encoding="utf-8"))
		xinit_path.unlink(missing_ok=True)

	with (
		patch.object(launcher.tempfile, "gettempdir", return_value=str(tmp_path)),
		patch.object(launcher.os, "execvp", side_effect=fake_execvp),
	):
		launcher.launch_x11(session, {})
		assert len(captured_scripts) == 1
		assert "sleep 4 &&" not in captured_scripts[0]
		assert "UPower.KbdBacklight.SetBrightness" in captured_scripts[0]
		assert "exec i3" in captured_scripts[0]
