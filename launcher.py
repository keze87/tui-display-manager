#!/usr/bin/env python3
"""
launcher.py — Launcher del Carpincho.

Selector interactivo de entornos de escritorio Wayland y X11 en terminal (Textual TUI)
con fondo animado procedural (Snake bot A*), gestión de fondos y demonios del sistema.
"""

import asyncio
import heapq
import itertools
import json
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Footer, Header, Label, OptionList, ProgressBar
from textual.widgets.option_list import Option


def get_config_path() -> Path:
	"""Devuelve la ruta al archivo de configuración (~/.config/carpincho/launcher.json)."""
	env_cfg = os.environ.get("CARPINCHO_CONFIG_DIR", "").strip()
	if env_cfg:
		cfg_dir = Path(env_cfg).expanduser().resolve()
	elif sys.platform == "win32":
		cfg_dir = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "carpincho"
	elif sys.platform == "darwin":
		cfg_dir = Path.home() / "Library" / "Application Support" / "carpincho"
	else:
		cfg_dir = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "carpincho"
	return cfg_dir / "launcher.json"


CONFIG_PATH = get_config_path()


def _mirror_quadrant(points: list[tuple[float, float]], flip_x: bool, flip_y: bool) -> list[tuple[float, float]]:
	"""Refleja una polilínea de la esquina arriba-izquierda a otro cuadrante."""
	return [((1 - px) if flip_x else px, (1 - py) if flip_y else py) for px, py in points]


def _build_symmetric_walls(
	base_quadrant: list[list[tuple[float, float]]],
	extra: list[list[tuple[float, float]]],
) -> list[list[tuple[float, float]]]:
	"""Refleja `base_quadrant` (dibujado arriba-izquierda) en los 4 cuadrantes
	y le suma `extra` (piezas ya simétricas, como el anillo exterior)."""
	templates: list[list[tuple[float, float]]] = []
	for polyline in base_quadrant:
		for flip_x, flip_y in [
			(False, False),
			(True, False),
			(False, True),
			(True, True),
		]:
			templates.append(_mirror_quadrant(polyline, flip_x, flip_y))
	templates.extend(extra)
	return templates


# ==============================================================================
# WIDGETS DE FONDOS
# ==============================================================================


class SnakeBot:
	"""Representa a una de las serpientes controladas por IA."""

	def __init__(self, head_color: str, body_color: str):
		self.head_color = head_color
		self.body_color = body_color
		self.body: list[tuple[int, int]] = []
		self.grow_pending: int = 0


class SnakeBackground(Widget):
	"""Un fondo animado que recrea el clásico Snake de Nokia en modo automático.

	Mejoras respecto a la versión original:
	  - La serpiente y la comida evitan la zona del selector de escritorio (dialog).
	  - Hay paredes/obstáculos estáticos en el mapa que complican el recorrido.
	  - Dos manzanas simultáneas: el bot persigue la más cercana.
	  - El bot intenta un movimiento aleatorio válido cuando el greedy lo acorrala.
	"""

	# Dimensiones del #dialog según el CSS: width: 50, más 2 cols de padding a cada lado
	# y el borde => zona total ~54 cols. La altura varía pero 10 filas es un estimado
	# conservador que nunca bloquea toda la pantalla.
	DIALOG_W = 56  # ancho de la zona prohibida (centrada horizontalmente)
	DIALOG_H = 12  # alto de la zona prohibida (centrada verticalmente)

	# ---------------------------------------------------------------------------
	# Diseño del nivel (paredes)
	#
	# En vez de tirar segmentos sueltos a mano, se arma UN cuarto del mapa
	# (arriba-izquierda: una habitación con "puertas" + un corredor diagonal
	# + un pasillo en L) y se refleja en espejo sobre los dos ejes para
	# conseguir los otros tres cuartos. Así el nivel queda simétrico y
	# prolijo sin repetir coordenadas a mano cuatro veces. Encima de eso se
	# agrega un anillo romboidal exterior (con diagonales de verdad, no solo
	# escalones H/V) y un puñado de pilares aislados para dar cobertura.
	#
	# Cada plantilla es una polilínea: lista de puntos (fracción de ancho,
	# fracción de alto) que se van uniendo de a pares. Los segmentos pueden
	# ser horizontales, verticales O diagonales — _build_walls ahora dibuja
	# cualquier ángulo (ver _line_cells).
	# ---------------------------------------------------------------------------

	_BASE_QUADRANT_WALLS: ClassVar[list[list[tuple[float, float]]]] = [
		# "Bracket" en la esquina: solo dos lados (techo + lateral), a
		# propósito NUNCA cerrado — un bracket no puede embolsar un área por
		# más paredes que le agreguemos alrededor, así que no hace falta
		# calcular puertas a mano ni verificar que quede algo transitable.
		[(0.06, 0.08), (0.26, 0.08)],
		[(0.06, 0.08), (0.06, 0.26)],
		# Guía diagonal que sale del bracket hacia el centro: un trazo suelto
		# (no se conecta con nada más), así que tampoco puede cerrar nada.
		[(0.06, 0.26), (0.15, 0.35)],
		# Acento suelto más abajo, separado del resto, solo para textura.
		[(0.10, 0.50), (0.10, 0.60)],
	]

	# Acentos diagonales cerca del borde exterior: tiritas cortas y
	# DESCONECTADAS entre sí (a diferencia de un anillo cerrado) para que no
	# puedan encerrar el área central y separarla del resto del mapa.
	_DIAMOND_RING: ClassVar[list[list[tuple[float, float]]]] = [
		[(0.46, 0.04), (0.54, 0.10)],
		[(0.90, 0.46), (0.84, 0.54)],
		[(0.54, 0.96), (0.46, 0.90)],
		[(0.10, 0.54), (0.16, 0.46)],
	]

	WALL_TEMPLATES: ClassVar[list[list[tuple[float, float]]]] = _build_symmetric_walls(
		_BASE_QUADRANT_WALLS, _DIAMOND_RING
	)

	# Pilares sueltos (bloques pequeños) repartidos con la misma simetría de 4
	# cuadrantes, para dar cobertura extra y cortar líneas de visión largas.
	PILLAR_TEMPLATES: ClassVar[list[tuple[float, float]]] = [
		(0.30, 0.50),
		(0.70, 0.50),
		(0.50, 0.20),
		(0.50, 0.80),
	]

	# Probabilidad de que un bot, en vez de actuar "a propósito", haga un
	# movimiento válido al azar (le da algo de vida/imprevisibilidad).
	RANDOM_MOVE_CHANCE = 0.15

	# Probabilidad de que, cuando SÍ actúa a propósito y no tiene una mordida
	# a mano, decida ir a cazar la cola de otra serpiente en vez de ir por
	# comida. Con esto el ataque es "intencional" (persiguen colas de
	# verdad, no solo se comen lo que se cruza) sin que la comida deje de
	# importar.
	AGGRESSION_CHANCE = 0.35

	def on_mount(self) -> None:
		self.grid_width = 0
		self.grid_height = 0
		self.bots: list[SnakeBot] = []
		self.food: list[tuple[int, int]] = []
		self.walls: set[tuple[int, int]] = set()
		self.dialog_cells: set[tuple[int, int]] = set()
		# Velocidad de refresco del Snake
		self.timer = self.set_interval(0.06, self.tick)

	def on_resize(self, event) -> None:
		self.grid_width = max(1, event.size.width)
		self.grid_height = max(1, event.size.height)
		self.reset_game()

	@staticmethod
	def _line_cells(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
		"""Bresenham: todas las celdas entre dos puntos. A diferencia de la
		versión vieja (que solo sabía dibujar horizontal o vertical), esto
		soporta cualquier ángulo — es lo que permite las diagonales de la
		habitación y del anillo exterior."""
		cells = []
		dx = abs(x1 - x0)
		dy = -abs(y1 - y0)
		sx = 1 if x0 < x1 else -1
		sy = 1 if y0 < y1 else -1
		err = dx + dy
		x, y = x0, y0
		while True:
			cells.append((x, y))
			if x == x1 and y == y1:
				break
			e2 = 2 * err
			if e2 >= dy:
				err += dy
				x += sx
			if e2 <= dx:
				err += dx
				y += sy
		return cells

	def _build_walls(self) -> None:
		"""Genera las celdas de pared y del dialog a partir de las plantillas."""
		self.walls = set()
		self.dialog_cells = set()

		# --- Zona del dialog (centrada) ---
		dw = min(self.DIALOG_W, self.grid_width)
		dh = min(self.DIALOG_H, self.grid_height)
		dx0 = (self.grid_width - dw) // 2
		dy0 = (self.grid_height - dh) // 2
		for y in range(dy0, dy0 + dh):
			for x in range(dx0, dx0 + dw):
				self.dialog_cells.add((x, y))

		# --- Paredes del mapa: cada plantilla es una polilínea completa, no
		# solo su primer y último punto, así que recorremos los tramos de a
		# pares y los unimos con Bresenham (soporta H/V/diagonal).
		for polyline in self.WALL_TEMPLATES:
			cells = [(int(px * self.grid_width), int(py * self.grid_height)) for px, py in polyline]
			for (x0, y0), (x1, y1) in itertools.pairwise(cells):
				for cell in self._line_cells(x0, y0, x1, y1):
					if cell not in self.dialog_cells:
						self.walls.add(cell)

		# --- Pilares sueltos: pequeños bloques en cruz para cortar líneas de
		# visión largas sin llegar a formar un pasillo.
		for px, py in self.PILLAR_TEMPLATES:
			cx = int(px * self.grid_width)
			cy = int(py * self.grid_height)
			for dx, dy in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)]:
				cell = (cx + dx, cy + dy)
				if 0 <= cell[0] < self.grid_width and 0 <= cell[1] < self.grid_height and cell not in self.dialog_cells:
					self.walls.add(cell)

	def _is_blocked(self, x: int, y: int) -> bool:
		"""True si la celda está fuera de los límites, es pared o es zona del dialog."""
		if not (0 <= x < self.grid_width and 0 <= y < self.grid_height):
			return True
		return (x, y) in self.walls or (x, y) in self.dialog_cells

	def reset_game(self) -> None:
		if self.grid_width < 5 or self.grid_height < 5:
			return

		self._build_walls()

		# Inicializamos tres serpientes de diferentes colores
		self.bots = [
			SnakeBot(head_color="#8be9fd", body_color="#50fa7b"),  # Cyan/Verde
			SnakeBot(head_color="#ff79c6", body_color="#bd93f9"),  # Rosa/Violeta
			SnakeBot(head_color="#f1fa8c", body_color="#ffb86c"),  # Amarillo/Naranja
		]

		for bot in self.bots:
			self._respawn_bot(bot)

		self.food = []
		for _ in range(3):
			self.spawn_food()

	def _respawn_bot(self, bot: SnakeBot) -> None:
		"""Encuentra un lugar seguro para regenerar a la serpiente."""
		occupied = set()
		for b in self.bots:
			occupied.update(b.body)

		for _ in range(100):
			cx = random.randint(0, self.grid_width - 1)
			cy = random.randint(0, self.grid_height - 1)

			# Intentamos armar el cuerpo inicial hacia la izquierda
			new_body = []
			for i in range(4):
				nx = cx - i
				if self._is_blocked(nx, cy) or (nx, cy) in occupied:
					break
				new_body.append((nx, cy))
			else:  # Si completó el bucle sin chocar
				bot.body = new_body
				bot.grow_pending = 0
				return

		# Fallback: se queda muerta hasta el próximo reinicio
		bot.body = []
		bot.grow_pending = 0

	def _free_cell(self, x: int, y: int) -> bool:
		"""True si la celda está libre (no bloqueada y no ocupada por la serpiente)."""
		return not self._is_blocked(x, y) and (x, y) not in self.snake

	def spawn_food(self) -> None:
		"""Genera una manzana en un lugar libre y fuera de la zona del dialog."""
		occupied = set(self.food)
		for b in self.bots:
			occupied.update(b.body)

		for _ in range(100):
			fx = random.randint(0, self.grid_width - 1)
			fy = random.randint(0, self.grid_height - 1)
			if (fx, fy) not in occupied and not self._is_blocked(fx, fy):
				self.food.append((fx, fy))
				return
		# Fallback: primer lugar libre
		for y in range(self.grid_height):
			for x in range(self.grid_width):
				if (x, y) not in occupied and not self._is_blocked(x, y):
					self.food.append((x, y))
					return

	def _find_path(
		self,
		start: tuple[int, int],
		target: tuple[int, int],
		occupied: set,
		max_expansions: int = 1500,
	) -> list[tuple[int, int]] | None:
		"""Encuentra un camino corto hacia el objetivo con A* (heurística Manhattan).

		Antes esto era un BFS liso, que en tableros grandes termina visitando
		buena parte de la grilla incluso cuando la comida está cerca (explora
		"a ciegas" en todas direcciones por igual). A* prioriza expandir las
		celdas que van acercándose al objetivo, así que en la práctica visita
		muchas menos celdas para llegar al mismo resultado. También se dejó
		de reconstruir `path + [(nx, ny)]` en cada paso (era O(n) por nodo,
		O(n²) en total); ahora se reconstruye una sola vez al final.

		`max_expansions` corta la búsqueda si se pincha: con el laberinto de
		paredes, un objetivo inalcanzable (o encerrado en otro sector) puede
		hacer que A* tenga que visitar CASI TODA la región conectada antes de
		darse por vencido — y eso se paga muchas veces por tick (una comida,
		una cola rival, otra comida...). Cortar la búsqueda temprano cambia
		"no hay camino" por "no encontré camino a tiempo", que en la práctica
		es lo mismo para este juego de fondo: si total no lo iba a alcanzar
		pronto, mejor probar otro objetivo o caer al azar.
		"""

		def heuristic(cell: tuple[int, int]) -> int:
			return abs(cell[0] - target[0]) + abs(cell[1] - target[1])

		counter = 0  # desempate estable para el heap (evita comparar tuplas de celdas)
		open_heap = [(heuristic(start), counter, start)]
		came_from: dict[tuple[int, int], tuple[int, int]] = {}
		best_cost = {start: 0}
		expansions = 0

		while open_heap:
			_, _, current = heapq.heappop(open_heap)

			if current == target:
				path = []
				while current != start:
					path.append(current)
					current = came_from[current]
				path.reverse()
				return path

			expansions += 1
			if expansions > max_expansions:
				return None

			cx, cy = current
			cost = best_cost[current]
			for dx, dy in [(0, -1), (0, 1), (-1, 0), (1, 0)]:
				neighbor = (cx + dx, cy + dy)
				if self._is_blocked(*neighbor) or neighbor in occupied:
					continue
				new_cost = cost + 1
				if new_cost < best_cost.get(neighbor, float("inf")):
					best_cost[neighbor] = new_cost
					came_from[neighbor] = current
					counter += 1
					heapq.heappush(open_heap, (new_cost + heuristic(neighbor), counter, neighbor))

		return None

	def tick(self) -> None:
		if self.grid_width == 0 or self.grid_height == 0:
			return

		alive_bots = [b for b in self.bots if b.body]
		if not alive_bots:
			# Reviven todas juntas únicamente cuando no queda ninguna viva
			for bot in self.bots:
				self._respawn_bot(bot)
			return

		for bot in self.bots:
			if not bot.body:
				continue

			head_x, head_y = bot.body[0]

			# Separamos el cuerpo de cada rival en dos partes con reglas distintas:
			#   - cuerpo (todo menos la cola): chocar ahí es letal, se trata igual
			#     que una pared.
			#   - cola (última celda): es el único lugar donde SÍ se puede pisar a
			#     otra serpiente — y hacerlo la mata entera. `enemy_tails` mapea
			#     cada celda de cola a su dueño para poder resolver la mordida.
			enemy_body_blocking = set()
			enemy_tails: dict[tuple[int, int], SnakeBot] = {}
			for b in self.bots:
				if b is bot or not b.body:
					continue
				enemy_body_blocking.update(b.body[:-1])
				enemy_tails[b.body[-1]] = b

			# La cola se libera este turno si no hay que crecer, así que no cuenta
			# como obstáculo. Se calcula una sola vez y se reusa para los moves
			# válidos y para el pathfinding (antes se recalculaba, como set nuevo,
			# por cada manzana del tablero).
			body_no_tail = set(bot.body[:-1])

			safe_moves = []
			bite_moves = []
			for dx, dy in [(0, -1), (0, 1), (-1, 0), (1, 0)]:
				nx, ny = head_x + dx, head_y + dy
				cell = (nx, ny)
				if self._is_blocked(nx, ny) or cell in body_no_tail or cell in enemy_body_blocking:
					continue
				if cell in enemy_tails:
					bite_moves.append(cell)
				else:
					safe_moves.append(cell)

			all_moves = safe_moves + bite_moves
			if not all_moves:
				# Se acorraló a sí misma, chocó con una pared o con el cuerpo de
				# otra serpiente. Muere.
				bot.body = []
				continue

			# Los obstáculos "duros" para pathfinding son los mismos que bloquean
			# el movimiento directo, salvo las colas rivales: esas se dejan pasar
			# porque son un objetivo válido (y hasta se puede pasar de largo por
			# encima de una si no es el destino).
			hard_obstacles = enemy_body_blocking | body_no_tail

			# Lógica de decisión: X% random, resto a propósito
			if random.random() < self.RANDOM_MOVE_CHANCE:
				next_head = random.choice(all_moves)
			elif bite_moves:
				# Si hay una cola rival justo al lado, siempre se prioriza la
				# mordida inmediata por sobre cualquier otro plan.
				next_head = random.choice(bite_moves)
			else:
				next_head = None

				# Ataque intencional: de vez en cuando el bot deja de lado la
				# comida y va derecho a cazar la cola rival más cercana usando
				# A*, en vez de solo aprovechar mordidas que se le crucen.
				if enemy_tails and random.random() < self.AGGRESSION_CHANCE:
					tails_by_distance = sorted(
						enemy_tails.keys(),
						key=lambda t: abs(t[0] - head_x) + abs(t[1] - head_y),
					)
					for target in tails_by_distance:
						path = self._find_path((head_x, head_y), target, hard_obstacles)
						if path:
							next_head = path[0]
							break

				if next_head is None:
					# Antes se corría un pathfinding completo contra CADA manzana
					# del tablero y se quedaba con el camino más corto (hasta 3
					# búsquedas completas por serpiente, por tick). Probamos
					# primero la manzana más cercana en distancia Manhattan y
					# cortamos apenas encontramos un camino real: en la enorme
					# mayoría de los casos la más cercana en línea recta también
					# lo es en camino real, así que se ahorran búsquedas
					# completas sin cambiar el comportamiento visible.
					foods_by_distance = sorted(
						self.food,
						key=lambda f: abs(f[0] - head_x) + abs(f[1] - head_y),
					)
					for target in foods_by_distance:
						path = self._find_path((head_x, head_y), target, hard_obstacles)
						if path:
							next_head = path[0]
							break

				if next_head is None:
					# Fallback al azar si no hay ruta segura a ninguna manzana ni cola
					next_head = random.choice(all_moves)

			# Aplicamos el movimiento
			bot.body.insert(0, next_head)

			# ¿Mordió la cola de otra serpiente? Si es así, se la come entera.
			victim = enemy_tails.get(next_head)
			if victim is not None and victim.body:
				bot.grow_pending += len(victim.body)
				victim.body = []

			# ¿Comió alguna manzana?
			if next_head in self.food:
				self.food.remove(next_head)
				self.spawn_food()
				# Las manzanas ahora las hacen crecer más rápido (ej: 3 segmentos)
				bot.grow_pending += 10

			# Manejo del crecimiento pendiente
			if bot.grow_pending > 0:
				bot.grow_pending -= 1
			else:
				bot.body.pop()

		self.refresh()

	# ---------------------------------------------------------------------------
	# Tablas de caracteres para el cuerpo de las serpientes
	#
	# Cada clave es (prev_dir, next_dir) donde:
	#   prev_dir = vector normalizado desde body[i-1] → body[i]  (de dónde viene)
	#   next_dir = vector normalizado desde body[i]   → body[i+1] (hacia dónde va)
	# Ambos son tuplas (dx, dy) con valores en {-1, 0, 1}.
	# ---------------------------------------------------------------------------

	# Opción C — rounded box-drawing (─│╭╮╯╰).  Visual orgánica y serpentina.
	# ╭╮╯╰ son U+256D–U+2570 (box drawing light arc), bien soportados en fuentes
	# modernas de terminal (Terminus, DejaVu, Hack, JetBrains Mono...).
	_BODY_CHARS: ClassVar[dict[tuple, str]] = {
		# Segmentos rectos horizontales
		(1, 0, 1, 0): "─",
		(1, 0, -1, 0): "─",
		(-1, 0, -1, 0): "─",
		(-1, 0, 1, 0): "─",
		# Segmentos rectos verticales
		(0, 1, 0, 1): "│",
		(0, 1, 0, -1): "│",
		(0, -1, 0, -1): "│",
		(0, -1, 0, 1): "│",
		# Curvas  (nombre según la esquina que ocupa visualmente)
		(1, 0, 0, -1): "╯",
		(0, 1, -1, 0): "╯",  # inferior-derecha
		(-1, 0, 0, -1): "╰",
		(0, 1, 1, 0): "╰",  # inferior-izquierda
		(1, 0, 0, 1): "╮",
		(0, -1, -1, 0): "╮",  # superior-derecha
		(-1, 0, 0, 1): "╭",
		(0, -1, 1, 0): "╭",  # superior-izquierda
	}
	# Cabeza: flecha que apunta hacia donde va la serpiente
	_HEAD_CHARS: ClassVar[dict[tuple, str]] = {
		(1, 0): "▶",
		(-1, 0): "◀",
		(0, -1): "▲",
		(0, 1): "▼",
	}
	# Cola: half-cap que apunta hacia el exterior del cuerpo
	_TAIL_CHARS: ClassVar[dict[tuple, str]] = {
		(1, 0): "╶",
		(-1, 0): "╴",
		(0, -1): "╵",
		(0, 1): "╷",
	}

	# ---------------------------------------------------------------------------
	# Fallback — opción B: heavy box-drawing (━┃┏┓┗┛).
	# Más compatible con fuentes bitmap de TTY antiguas; visual más arcade.
	# Para activar: intercambiar los tres dicts de arriba por los de abajo.
	# ---------------------------------------------------------------------------
	_BODY_CHARS_HEAVY: ClassVar[dict[tuple, str]] = {
		(1, 0, 1, 0): "━",
		(1, 0, -1, 0): "━",
		(-1, 0, -1, 0): "━",
		(-1, 0, 1, 0): "━",
		(0, 1, 0, 1): "┃",
		(0, 1, 0, -1): "┃",
		(0, -1, 0, -1): "┃",
		(0, -1, 0, 1): "┃",
		(1, 0, 0, -1): "┛",
		(0, 1, -1, 0): "┛",
		(-1, 0, 0, -1): "┗",
		(0, 1, 1, 0): "┗",
		(1, 0, 0, 1): "┓",
		(0, -1, -1, 0): "┓",
		(-1, 0, 0, 1): "┏",
		(0, -1, 1, 0): "┏",
	}
	_TAIL_CHARS_HEAVY: ClassVar[dict[tuple, str]] = {
		(1, 0): "╺",
		(-1, 0): "╸",
		(0, -1): "╹",
		(0, 1): "╻",
	}

	@staticmethod
	def _seg_dir(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
		"""Vector normalizado de a → b (solo componentes -1/0/1)."""
		dx = b[0] - a[0]
		dy = b[1] - a[1]
		return (
			(1 if dx > 0 else -1 if dx < 0 else 0),
			(1 if dy > 0 else -1 if dy < 0 else 0),
		)

	def _char_for_segment(self, body: list, i: int) -> str:
		"""Devuelve el carácter box-drawing correcto para el segmento i."""
		n = len(body)
		if n == 1:
			return "●"
		if i == 0:
			# Cabeza: dirección desde el cuello hacia la cabeza
			d = self._seg_dir(body[1], body[0])
			return self._HEAD_CHARS.get(d, "●")
		if i == n - 1:
			# Cola: dirección desde el penúltimo hacia el último
			d = self._seg_dir(body[-2], body[-1])
			return self._TAIL_CHARS.get(d, "╴")
		# Cuerpo: lookup por (prev_dir, next_dir) aplanado como clave de 4 enteros
		prev = self._seg_dir(body[i - 1], body[i])
		nxt = self._seg_dir(body[i], body[i + 1])
		key = (prev[0], prev[1], nxt[0], nxt[1])
		return self._BODY_CHARS.get(key, "─")

	def render(self) -> Text:
		if self.grid_width == 0 or self.grid_height == 0:
			return Text("")

		# Solo lo "dinámico" (comida + serpientes) va en el diccionario; las
		# paredes se consultan directo contra self.walls, que ya es un set.
		# Antes se volcaban también las paredes acá adentro cada frame, lo
		# cual era trabajo repetido: las paredes no cambian salvo en un
		# resize, así que no hace falta reconstruirlas 16 veces por segundo.
		cells = {}

		for f in self.food:
			cells[f] = ("●", "bold #ff5555")

		# Serpientes (las últimas sobrescriben en caso visual de colisión temporal)
		for bot in self.bots:
			if not bot.body:
				continue
			for i, segment in enumerate(bot.body):
				char = self._char_for_segment(bot.body, i)
				color = bot.head_color if i == 0 else bot.body_color
				cells[segment] = (char, color)

		wall_style = "#44475a"

		result = Text()
		for y in range(self.grid_height):
			# Agrupamos corridas de celdas con el mismo estilo y las volcamos
			# con un solo Text.append() por corrida, en vez de uno por celda.
			# Text.append() no es gratis (actualiza spans internos de Rich), y
			# en filas mayormente vacías esto pasa de "ancho" appends por fila
			# a 1: en una terminal grande (200x50) eso es la diferencia entre
			# ~10000 appends por frame y unos pocos cientos.
			run_chars: list[str] = []
			run_style = None

			for x in range(self.grid_width):
				cell = cells.get((x, y))
				if cell is not None:
					char, style = cell
				elif (x, y) in self.walls:
					char, style = "▓", wall_style
				else:
					char, style = " ", None

				if style != run_style:
					if run_chars:
						result.append("".join(run_chars), style=run_style)
					run_chars = []
					run_style = style
				run_chars.append(char)

			if run_chars:
				result.append("".join(run_chars), style=run_style)
			if y < self.grid_height - 1:
				result.append("\n")

		return result


class JournalBackground(Widget):
	"""Muestra el systemd journal en vivo."""

	def on_mount(self) -> None:
		self.lines = []
		self.run_journal()

	@work(exclusive=True)
	async def run_journal(self) -> None:
		# Agregamos -n 50 para que cargue algo de contexto apenas abre
		cmd = "journalctl -f --no-hostname -n 50 | ccze -A"

		# Arrancamos el subproceso de forma asincrónica
		process = await asyncio.create_subprocess_shell(
			cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
		)

		while True:
			# Leemos línea por línea a medida que el journal las va escupiendo
			line = await process.stdout.readline()
			if not line:
				break

			# Decodificamos y limpiamos el salto de línea final
			decoded_line = line.decode("utf-8", errors="replace").rstrip("\n")
			self.lines.append(decoded_line)

			# Mantenemos solo las últimas N líneas para no consumir RAM infinita
			if len(self.lines) > 100:
				self.lines = self.lines[-100:]

			# Le avisamos a Textual que hay una línea nueva para dibujar
			self.refresh()

	def render(self) -> Text:
		width, height = self.size
		if width == 0 or height == 0:
			return Text("")

		# Mostramos solo las líneas que entren en la altura actual de la pantalla
		visible_lines = self.lines[-height:] if height < len(self.lines) else self.lines
		full_text = "\n".join(visible_lines)

		# Magia negra: traduce los códigos ANSI de ccze a colores de Rich/Textual
		return Text.from_ansi(full_text)


# ==============================================================================
# SCREENS (PANTALLAS)
# ==============================================================================


class JournalScreen(Screen):
	"""Pantalla secundaria para ver el Journal."""

	BINDINGS: ClassVar[list[tuple[str, str, str]]] = [
		("j", "app.pop_screen", "Volver al Launcher"),
		("escape", "app.pop_screen", "Volver al Launcher"),
	]

	def compose(self) -> ComposeResult:
		yield Header(show_clock=True)
		yield JournalBackground()
		yield Footer()


class MainScreen(Screen):
	"""Pantalla principal con el menú y el fondo del Snake."""

	BINDINGS: ClassVar[list[tuple[str, str, str]]] = [
		("q", "quit_app", "Salir"),
		("escape", "quit_app", "Salir"),
		("tab", "cycle_wallpaper", "Fondo"),
		("j", "show_journal", "Ver Journal (j)"),
	]

	# Orden y etiquetas para el ciclo de fondo de pantalla
	WALL_CYCLE: ClassVar[list[tuple[str, str]]] = [
		("script", "Fondo: Script 󰋩"),
		("script_safe", "Fondo: Script PG 󰋩"),
		("image", "Fondo: Imagen estática 󰸉"),
		("none", "Fondo: Sin fondo "),
	]

	# Cuánto tarda el auto-select y cada cuánto se refresca la barra
	AUTO_SELECT_SECONDS = 20
	AUTO_SELECT_TICK = 0.1

	def __init__(self, sessions):
		super().__init__()
		self.sessions = sessions
		self._wall_idx = 0
		# Timer que auto-selecciona la primera opción si nadie toca nada
		self._auto_select_timer = None
		self._auto_select_elapsed = 0.0

	def compose(self) -> ComposeResult:
		yield SnakeBackground()
		yield Header(show_clock=True)
		with Vertical(id="dialog"):
			yield Label("🦫 Elegí tu entorno 🧉", id="title")

			options = [Option(session["name"], id=str(idx)) for idx, session in enumerate(self.sessions)]
			yield OptionList(*options, id="session_list")

			yield ProgressBar(
				total=self.AUTO_SELECT_SECONDS,
				show_percentage=False,
				show_eta=False,
				id="auto_select_bar",
			)

			_, label = self.WALL_CYCLE[self._wall_idx]
			yield Label(label, id="wall_mode")

		yield Footer()

	def on_mount(self) -> None:
		# Aseguramos que la lista tenga el foco para poder elegir con las flechitas
		self.query_one(OptionList).focus()
		# Si nadie toca nada en 10s, arrancamos la primera opción sola.
		# Un interval en vez de un timer único porque también nos sirve para
		# ir llenando la barra de progreso a cada paso.
		self._auto_select_timer = self.set_interval(self.AUTO_SELECT_TICK, self._tick_auto_select)

	def on_key(self, event) -> None:
		# Cualquier tecla cancela el auto-select (no importa cuál sea ni qué
		# widget la termine manejando, el evento burbujea hasta la Screen).
		if self._auto_select_timer is not None:
			self._auto_select_timer.stop()
			self._auto_select_timer = None
			self.query_one("#auto_select_bar", ProgressBar).display = False

	def _tick_auto_select(self) -> None:
		"""Avanza la cuenta regresiva y la barra; dispara el auto-select al llegar a 0."""
		self._auto_select_elapsed += self.AUTO_SELECT_TICK
		self.query_one("#auto_select_bar", ProgressBar).update(progress=self._auto_select_elapsed)

		if self._auto_select_elapsed >= self.AUTO_SELECT_SECONDS:
			self._auto_select_timer.stop()
			self._auto_select_timer = None
			if self.sessions:
				self._confirm_selection(0)

	def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
		self._confirm_selection(int(event.option.id))

	def _confirm_selection(self, selected_idx: int) -> None:
		selected_session = self.sessions[selected_idx].copy()  # Copiamos para no mutar la config original

		# Leemos el modo de fondo del estado interno (no hay widget Select)
		wall_value, _ = self.WALL_CYCLE[self._wall_idx]
		selected_session["wallpaper"] = wall_value

		self.app.exit(selected_session)

	def action_show_journal(self) -> None:
		self.app.push_screen("journal")

	def action_cycle_wallpaper(self) -> None:
		"""Cicla al siguiente modo de fondo de pantalla con TAB."""
		self._wall_idx = (self._wall_idx + 1) % len(self.WALL_CYCLE)
		_, label = self.WALL_CYCLE[self._wall_idx]
		self.query_one("#wall_mode", Label).update(label)

	def action_quit_app(self) -> None:
		self.app.exit(None)


# ==============================================================================
# APP PRINCIPAL
# ==============================================================================


class TtyDisplayManager(App[dict]):
	"""App de Textual para elegir y arrancar entornos de escritorio."""

	TITLE = "🦫 Launcher del Carpincho 🧉"

	CSS = """
	Screen {
		layers: background foreground;
	}
	MainScreen {
		align: center middle;
	}
	JournalScreen {
		align: center middle;
	}
	Header, Footer, #dialog {
		layer: foreground;
	}
	#dialog {
		padding: 1 2;
		border: solid $accent;
		width: 50;
		height: auto;
		background: $surface;
	}
	#title {
		text-align: center;
		text-style: bold;
		width: 100%;
		margin-bottom: 1;
		color: $text;
	}
	OptionList {
		border: none;
		background: $surface;
		height: auto;
	}
	#auto_select_bar {
		margin-top: 1;
		width: 100%;
		height: 1;
	}
	#auto_select_bar Bar {
		width: 100%;
	}
	#wall_mode {
		margin-top: 1;
		width: 100%;
		text-align: center;
		color: $text-muted;
	}
	SnakeBackground, JournalBackground {
		width: 100%;
		height: 100%;
		layer: background;
		background: black;
	}
	"""

	def __init__(self, config_data: dict):
		super().__init__()
		self.config_data = config_data
		self.sessions = self.config_data.get("sessions", [])

	def on_mount(self) -> None:
		# Instalamos la pantalla del journal para llamarla cuando queramos
		self.install_screen(JournalScreen(), "journal")
		# Montamos por defecto la pantalla principal
		self.push_screen(MainScreen(self.sessions))


# ==============================================================================
# FUNCIONES AUXILIARES DE ARRANQUE
# ==============================================================================


def launch_background_process(cmd: str):
	"""Imita el '& disown' de bash arrancando una sesión nueva."""
	subprocess.Popen(
		cmd,
		shell=True,
		stdout=subprocess.DEVNULL,
		stderr=subprocess.DEVNULL,
		start_new_session=True,
	)


def _resolve_existing_file(raw_path: str) -> Path | None:
	"""Resuelve una ruta de configuración y devuelve el Path solo si es un archivo existente."""
	cleaned = raw_path.strip()
	if not cleaned:
		return None
	candidate = Path(cleaned).expanduser()
	return candidate if candidate.is_file() else None


def handle_wallpaper(wallpaper_type: str, settings: dict):
	"""Dispara la tarea de fondo de pantalla correspondiente."""
	wall_script = _resolve_existing_file(settings.get("wallpaper_script", ""))
	static_img = _resolve_existing_file(settings.get("static_wallpaper", ""))

	if wallpaper_type == "script" and wall_script is not None:
		launch_background_process(f"sleep 4 && {wall_script}")
	elif wallpaper_type == "script_safe" and wall_script is not None:
		launch_background_process(f"sleep 4 && {wall_script} --safe")
	elif wallpaper_type == "image" and static_img is not None:
		launch_background_process(f"sleep 4 && plasma-apply-wallpaperimage '{static_img}'")


def launch_x11(session: dict, settings: dict):
	"""Arma el script de X11 y ejecuta startx."""
	# Usamos el directorio temporal del sistema en vez de hardcodear /tmp
	fd, temp_path = tempfile.mkstemp(prefix=".xinitrc-session.", dir=tempfile.gettempdir(), text=True)

	with os.fdopen(fd, "w") as f:
		f.write("#!/bin/sh\n\n")

		# 1. Comandos extra (Variables de entorno, demonios)
		for cmd in session.get("extra_cmds", []):
			f.write(f"{cmd}\n")

		# 2. Lógica del fondo de pantalla
		wall_type = session.get("wallpaper")
		wall_script = _resolve_existing_file(settings.get("wallpaper_script", ""))
		static_img = _resolve_existing_file(settings.get("static_wallpaper", ""))
		if wall_type == "script" and wall_script is not None:
			f.write(f"bash -c 'sleep 4 && {wall_script}' &\n")
		elif wall_type == "script_safe" and wall_script is not None:
			f.write(f"bash -c 'sleep 4 && {wall_script} --safe' &\n")
		elif wall_type == "image" and static_img is not None:
			f.write(f"bash -c 'sleep 1 && plasma-apply-wallpaperimage {static_img}' &\n")

		# 3. Ajustes de hardware
		f.write(
			'dbus-send --system --type=method_call --dest="org.freedesktop.UPower" '
			'"/org/freedesktop/UPower/KbdBacklight" '
			'"org.freedesktop.UPower.KbdBacklight.SetBrightness" int32:1 || true\n'
		)

		# 4. Ejecutar WM
		wm_command = session.get("wm_command")
		f.write(f"\nexec {wm_command}\n")

	os.chmod(temp_path, 0o755)

	# Le pasamos el control a startx
	vt = os.environ.get("XDG_VTNR", "1")
	os.execvp("startx", ["startx", temp_path, "--", f"vt{vt}"])


# ==============================================================================
# LÓGICA PRINCIPAL
# ==============================================================================

if __name__ == "__main__":
	try:
		with open(CONFIG_PATH, "r", encoding="utf-8") as f:
			config = json.load(f)
	except (OSError, json.JSONDecodeError) as e:
		print(f"Uh, hubo un bardo al cargar la config en {CONFIG_PATH}: {e}")
		sys.exit(1)

	app = TtyDisplayManager(config)
	selected_session = app.run()

	# Chequeo de TTY / Display
	if os.environ.get("DISPLAY") or os.environ.get("XDG_VTNR") != "1":
		print("Omitiendo TTY Display Manager: Ya hay una pantalla activa o no estás en la TTY1.")
		sys.exit(0)

	if not selected_session:
		print("Nos re vimos...")
		sys.exit(0)

	settings = config.get("settings", {})
	session_type = selected_session.get("type")

	os.system("clear")

	if session_type == "wayland":
		handle_wallpaper(selected_session.get("wallpaper", "none"), settings)
		cmd_parts = selected_session["command"].split()
		os.execvp(cmd_parts[0], cmd_parts)

	elif session_type == "x11":
		launch_x11(selected_session, settings)
