import argparse
import json
import student_auth
import time
import random
import re
import FreeSimpleGUI as sg


# --- Constants  ---
GRID_SIZE = 10
GAME_LOOP_TIMEOUT_MS = 100  # This is in milliseconds

CLIENT_ASSET_CONFIG = {
    'hq': {'size': 5, 'count': 1},
    'warehouse': {'size': 3, 'count': 2},
    'store': {'size': 2, 'count': 3}
}

# --- Dashboard constants (Coffee House theme) ---
TEAM_NAME = "The Bean Counterattack"
WIN_TARGET = 750000                     # first to $750,000 net damage wins
ROWS = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]
COLS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
ALL_CELLS = {f"{row}{col}" for row in ROWS for col in COLS}

# Dollar value of one Breach on each asset type
ASSET_VALUES = {"hq": 100000, "warehouse": 80000, "store": 25000}

COLOR = {
    "bg": "#F6EEE3",         # cream
    "card": "#FFF9F1",       # foam
    "espresso": "#3B2418",   # dark brown text and headers
    "mocha": "#6F4E37",
    "latte": "#C8A27C",
    "empty": "#EADBC8",      # untouched cell
    "dim": "#9C7B62",
    "hq": "#3B2418",         # Roastery = espresso
    "warehouse": "#8B5A2B",  # Bean Warehouse = medium roast
    "store": "#C8A27C",      # Cafe = latte
    "breach": "#C0392B",     # spilled-coffee red
    "block": "#D9C7B3",
    "good": "#5B8C3A",       # coffee-plant green
}
LETTER = {"hq": "R", "warehouse": "W", "store": "C"}
NAMES = {"hq": "Roastery", "warehouse": "Bean Warehouse", "store": "Cafe"}

CELL_FONT = ("Georgia", 12, "bold")
TITLE_FONT = ("Georgia", 20, "bold italic")

# --- Helper Functions  ---


def handle_api_error(response):
    """A helper to parse and print API errors from JSON or raw text."""
    try:
        # Try to parse the JSON and get the specific error message
        error_json = response.json()
        error_message = error_json.get("error", response.text)
        print(f"Error: {response.status_code} - {error_message}")
    except:
        # Fallback for non-JSON responses
        print(f"Error: {response.status_code} - {response.text}")


def handle_command_line():
    """A helper to parse command-line arguments and options."""

    parser = argparse.ArgumentParser(description="Supply Chain Showdown Client")

    # Add global arguments to the main parser
    parser.add_argument("--team-id", required=False, help="Your unique team identifier")
    parser.add_argument("--opponent-id", required=False, help="Opponent unique team identifier")
    parser.add_argument("--server-url", required=False,
                        help="Base URL of the game server (e.g., http://localhost:8080). Defaults to value in client_config.json if not provided.")

    subparsers = parser.add_subparsers(dest="action",
                                       help="Action to perform (for testing purposes). If omitted, client runs in tournament mode.")

    # Subcommand for 'join'
    join_parser = subparsers.add_parser("join", help="Join a game")
    join_parser.add_argument("--game-id", help="The ID of the game to join (optional, server may assign)")
    join_parser.add_argument("--opponent-id",
                             help="Team ID of your opponent (required for 'join' in tournament mode, ignored in dev mode)")

    # Subcommand for 'place-assets'
    place_assets_parser = subparsers.add_parser("place-assets", help="Place your assets on the grid")
    place_assets_parser.add_argument("--game-id", required=True, help="The ID of the game to interact with")
    place_assets_parser.add_argument("--placements-file",
                                     help="Path to a JSON file containing asset placement data. If not provided, your logic s.")

    # Subcommand for 'hack'
    hack_parser = subparsers.add_parser("hack", help="Perform a hack on an opponent's cell")
    hack_parser.add_argument("--game-id", required=True, help="The ID of the game to interact with")
    hack_parser.add_argument("--coords",
                             help="Coordinate string for the 'hack' action (e.g., 'C5'). If not provided, your logic decides.")

    # Subcommand for 'status'
    status_parser = subparsers.add_parser("status", help="Get the current game status")
    status_parser.add_argument("--game-id", required=True, help="The ID of the game to interact with")

    # Parse arguments
    args = parser.parse_args()

    # If an action is specified, team-id is required.
    if args.action and not args.team_id:
        parser.error(f"--team-id is required for the '{args.action}' action.")

    return args


def find_line_target(opponent_grid_view, known_breaches, locally_hacked):
    """
    If two adjacent cells have been breached and belong
    to the same asset type, continue attacking that line.
    """

    if opponent_grid_view is None:
        return None

    for coord, asset_type in known_breaches.items():

        row = ord(coord[0]) - 65
        col = int(coord[1:]) - 1

        # Check right and down to find adjacent matching hits
        for dr, dc in [(0, 1), (1, 0)]:

            neighbor_row = row + dr
            neighbor_col = col + dc

            if not (0 <= neighbor_row < 10 and 0 <= neighbor_col < 10):
                continue

            neighbor = f"{chr(65 + neighbor_row)}{neighbor_col + 1}"

            if known_breaches.get(neighbor) != asset_type:
                continue

            # Two adjacent hits found! Try extending the line.
            candidates = [
                (row - dr, col - dc),
                (neighbor_row + dr, neighbor_col + dc)
            ]

            for r, c in candidates:

                if not (0 <= r < 10 and 0 <= c < 10):
                    continue

                target = f"{chr(65 + r)}{c + 1}"

                if target in locally_hacked:
                    continue

                if opponent_grid_view[r][c] != '.':
                    continue

                return target

    return None


def decide_hack_coordinates(opponent_grid_view=None,
                            locally_hacked=None,
                            known_breaches=None):
    """
    Weighted Hunt-and-Target Strategy.

    1. Evaluate possible building locations.
    2. Prioritize high-value buildings.
    3. Use previous breaches to find neighboring building cells.
    4. Avoid blocked and previously hacked coordinates.
    5. Reevaluate after every turn.
    """

    if locally_hacked is None:
        locally_hacked = set()

    if known_breaches is None:
        known_breaches = {}

    # First priority: extend any two adjacent matching Breaches
    line_target = find_line_target(
        opponent_grid_view,
        known_breaches,
        locally_hacked
    )

    if line_target is not None:
        return line_target

    if opponent_grid_view is None:
        opponent_grid_view = [
            ['.' for _ in range(GRID_SIZE)]
            for _ in range(GRID_SIZE)
        ]

    # Monetary value of each building cell
    VALUES = {
        "hq": 100000,
        "warehouse": 80000,
        "store": 25000
    }

    # Building sizes and counts
    BUILDINGS = {
        "hq": (5, 1),
        "warehouse": (3, 2),
        "store": (2, 3)
    }

    # Store scores for possible next attacks
    scores = {}

    # Identify every cell we have not attacked
    available = []

    for row in range(GRID_SIZE):
        for col in range(GRID_SIZE):
            coord = f"{chr(65 + row)}{col + 1}"

            if coord in locally_hacked:
                continue

            if opponent_grid_view[row][col] != '.':
                continue

            available.append(coord)
            scores[coord] = 0

    if not available:
        return None

    # Where the HQ cells we've already found are (all must be in ONE building)
    known_hq_cells = {
        (ord(coord[0]) - 65, int(coord[1:]) - 1)
        for coord, building_type in known_breaches.items()
        if building_type == "hq"
    }

    # Evaluate possible placements for each building type
    for asset_type, (size, count) in BUILDINGS.items():

        value = VALUES[asset_type]

        # If all cells of this building type have been found,
        # we do not need to search for more.
        discovered = sum(
            1 for t in known_breaches.values()
            if t == asset_type
        )

        if discovered >= size * count:
            continue

        # Examine every possible starting location
        for row in range(GRID_SIZE):
            for col in range(GRID_SIZE):

                # Try horizontal and vertical placements
                for horizontal in [True, False]:

                    cells = []

                    for i in range(size):
                        r = row
                        c = col

                        if horizontal:
                            c += i
                        else:
                            r += i

                        if r >= GRID_SIZE or c >= GRID_SIZE:
                            cells = []
                            break

                        cells.append((r, c))

                    if not cells:
                        continue

                    # Check whether this placement is possible
                    possible = True
                    matching_hits = 0

                    # For HQ, all discovered HQ cells must belong
                    # to the same 5-cell building.
                    if asset_type == "hq":
                        if known_hq_cells and not known_hq_cells.issubset(set(cells)):
                            continue

                    for r, c in cells:
                        coord = f"{chr(65 + r)}{c + 1}"
                        cell = opponent_grid_view[r][c]

                        # A previous Block rules out this placement
                        if cell == '~':
                            possible = False
                            break

                        # A known hit on a DIFFERENT building
                        # type also rules out this placement
                        if coord in known_breaches:
                            if known_breaches[coord] != asset_type:
                                possible = False
                                break
                            matching_hits += 1

                    if not possible:
                        continue

                    # Give extra weight to possible placements
                    # connected to buildings we already found.
                    if matching_hits == 0:
                        multiplier = 1
                    elif matching_hits == 1:
                        multiplier = 25
                    elif matching_hits == 2:
                        multiplier = 75
                    elif matching_hits == 3:
                        multiplier = 150
                    else:
                        multiplier = 250

                    # Add points to unexplored cells
                    for r, c in cells:
                        coord = f"{chr(65 + r)}{c + 1}"

                        if coord not in scores:
                            continue

                        bonus = 1

                        # If we already have 2+ hits in a possible placement,
                        # strongly prioritize completing that line.
                        if matching_hits >= 2:
                            bonus = 3

                        scores[coord] += value * count * multiplier * bonus

    # Slight preference for checkerboard cells (every building is at least
    # two cells long). Useful while searching, less important after we've
    # found valuable buildings, so only apply it before our first breach.
    if not known_breaches:
        for coord in available:
            row = ord(coord[0]) - 65
            col = int(coord[1:]) - 1

            if (row + col) % 2 == 0:
                scores[coord] *= 1.3

    # Find the highest score
    best_score = max(scores.values())

    # Randomize ties so games are less predictable
    best_cells = [
        coord for coord, score in scores.items()
        if score == best_score
    ]

    return random.choice(best_cells)


def _cells_for(row, col, length, horizontal):
    if horizontal:
        return [(row, col + i) for i in range(length)]
    return [(row + i, col) for i in range(length)]


def _to_coord(row, col):
    return f"{chr(ord('A') + row)}{col + 1}"

CORNER_CELLS = {(0, 0), (0, GRID_SIZE - 1), (GRID_SIZE - 1, 0), (GRID_SIZE - 1, GRID_SIZE - 1)}


def _chebyshev(a, b):
    """Distance between two (row, col) cells, counting diagonals as 1 step."""
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def _random_layout(min_dist):
    """Randomly place all buildings so every cell of one building is at least
    `min_dist` cells from every cell of any other building. Returns a dict,
    or None if it got stuck or if all four corners ended up covered."""
    placed = []
    layout = {asset_type: [] for asset_type in CLIENT_ASSET_CONFIG}
    for asset_type, cfg in CLIENT_ASSET_CONFIG.items():  # largest first
        size = cfg['size']
        for _ in range(cfg['count']):
            for _attempt in range(200):
                horizontal = random.choice([True, False])
                row = random.randrange(GRID_SIZE if horizontal else GRID_SIZE - size + 1)
                col = random.randrange(GRID_SIZE - size + 1 if horizontal else GRID_SIZE)
                cells = _cells_for(row, col, size, horizontal)
                if any(_chebyshev(c, other) < min_dist
                       for building in placed
                       for other in building
                       for c in cells):
                    continue
                placed.append(cells)
                layout[asset_type].append([_to_coord(r, c) for r, c in cells])
                break
            else:
                return None
    occupied = {c for building in placed for c in building}
    if CORNER_CELLS <= occupied:  # all four corners covered, so reject
        return None
    return layout


def validate_placement(assets):
    """Return True only if the layout follows every placement rule."""
    try:
        if set(assets.keys()) != set(CLIENT_ASSET_CONFIG.keys()):
            return False
        seen = set()
        for asset_type, cfg in CLIENT_ASSET_CONFIG.items():
            buildings = assets[asset_type]
            if not isinstance(buildings, list) or len(buildings) != cfg['count']:
                return False
            for building in buildings:
                if len(building) != cfg['size']:
                    return False
                points = []
                for coord in building:
                    if not re.fullmatch(r'[A-J](10|[1-9])', coord) or coord in seen:
                        return False
                    seen.add(coord)
                    points.append((ord(coord[0]) - 65, int(coord[1:]) - 1))
                rows = {p[0] for p in points}
                cols = {p[1] for p in points}
                if len(rows) == 1:
                    line = sorted(cols)
                elif len(cols) == 1:
                    line = sorted(rows)
                else:
                    return False  # diagonal or scattered
                if line != list(range(line[0], line[0] + len(line))):
                    return False  # gaps
        return True
    except Exception:
        return False

def decide_asset_placement():
    """Randomly place 1 HQ, 2 warehouses, 3 stores, spread as far apart as
    the board allows, never covering all four corners."""
    for min_dist in (4, 3, 2, 1):  # most spread-out first
        for _attempt in range(300):
            layout = _random_layout(min_dist)
            if layout and validate_placement(layout):
                return layout
    # Safety net: known-valid layout
    return {
        "hq": [["B2", "C2", "D2", "E2", "F2"]],
        "warehouse": [["E8", "E9", "E10"], ["H4", "I4", "J4"]],
        "store": [["G6", "G7"], ["A8", "A9"], ["C4", "D4"]]
    }

# --- API Interaction Stubs ---


def do_join(server_url, team_id, opponent_id=None):
    """POST /join; return Game ID or None."""
    url = f"{server_url.rstrip('/')}/join"
    payload = {"team_id": team_id}
    if opponent_id:
        payload["opponent_id"] = opponent_id
    try:
        response = student_auth.post(url, data=payload)
        if response.status_code in (200, 201):
            data = response.json()
            return data.get("game_id")
        handle_api_error(response)
    except Exception as exc:
        print(f"Could not join game: {exc}")
    return None


_placed_games = set()


def do_place_assets(server_url, game_id, team_id, placements_data=None):
    """POST /{game_id}/place-assets; return True only on success. Places once per game."""
    if game_id in _placed_games:
        print("Assets already placed for this game; skipping.")
        return True
    if placements_data is None:
        placements_data = decide_asset_placement()
    if not validate_placement(placements_data):
        print("Placement failed local validation; not sending.")
        return False
    url = f"{server_url.rstrip('/')}/{game_id}/place-assets"
    payload = {"team_id": team_id, "assets": placements_data}
    try:
        response = student_auth.post(url, data=payload)
        if response.status_code in (200, 201):
            _placed_games.add(game_id)
            print("Assets placed successfully.")
            return True
        handle_api_error(response)
    except Exception as exc:
        print(f"Could not place assets: {exc}")
    return False


def do_hack(server_url, game_id, team_id, coords=None):
    """POST /{game_id}/hack; return response JSON or None."""
    if coords is None:
        coords = decide_hack_coordinates()
    if not coords:
        print("No unused coordinates remain.")
        return None
    url = f"{server_url.rstrip('/')}/{game_id}/hack"
    payload = {"team_id": team_id, "coords": coords}
    try:
        response = student_auth.post(url, data=payload)
        if response.status_code == 200:
            result = response.json()
            print(f"Hack {coords}: {result}")
            return result
        handle_api_error(response)
    except Exception as exc:
        print(f"Could not hack {coords}: {exc}")
    return None


def do_get_status(server_url, game_id, team_id):
    """GET /{game_id}/status with team_id query parameter."""
    url = f"{server_url.rstrip('/')}/{game_id}/status"
    try:
        response = student_auth.get(url, params={"team_id": team_id})
        if response.status_code == 200:
            return response.json()
        handle_api_error(response)
    except Exception as exc:
        print(f"Could not get status: {exc}")
    return None


def display_grid(grid):
    """Format the server's 10x10 opponent_grid_view as a readable grid (text version)."""
    if not grid or len(grid) != GRID_SIZE:
        return "Waiting for grid data..."
    lines = ["    " + " ".join(f"{i:>2}" for i in range(1, 11))]
    for row_index, row in enumerate(grid):
        lines.append(f"{chr(65 + row_index)}   " + " ".join(f"{cell:>2}" for cell in row))
    return "\n".join(lines)


# --- Coffee House Dashboard (FreeSimpleGUI) ---


def setup_theme():
    """Register and switch to the cream/espresso Coffee House theme."""
    sg.theme_add_new("CoffeeHouse", {
        "BACKGROUND": COLOR["bg"], "TEXT": COLOR["espresso"], "INPUT": COLOR["card"],
        "TEXT_INPUT": COLOR["espresso"], "SCROLL": COLOR["latte"],
        "BUTTON": (COLOR["card"], COLOR["mocha"]), "PROGRESS": (COLOR["mocha"], COLOR["empty"]),
        "BORDER": 0, "SLIDER_DEPTH": 0, "PROGRESS_DEPTH": 0,
    })
    sg.theme("CoffeeHouse")


def asset_at(assets, cell):
    """Return which of OUR asset types sits on a cell, or None. (nested loops!)"""
    for asset_type in assets:                 # "hq", "warehouse", "store"
        for building in assets[asset_type]:   # each inner list
            if cell in building:
                return asset_type
    return None


def damage_taken(assets, opponent_attacks):
    """Add up the money the opponent has hacked from us (cells we've seen them hit)."""
    total = 0
    for cell in opponent_attacks:
        asset_type = asset_at(assets, cell)
        if asset_type is not None:
            total = total + ASSET_VALUES[asset_type]
    return total


def build_grid(prefix):
    """10x10 grid of Text cells made with NESTED LOOPS. Keys look like '-MY-B2-'."""
    def label(text):
        return sg.Text(text, size=(2, 1), pad=(1, 1), justification="center",
                       font=CELL_FONT, text_color=COLOR["dim"],
                       background_color=COLOR["card"])
    grid = [[label("")]]
    for col in COLS:
        grid[0].append(label(str(col)))
    for row in ROWS:                       # outer loop: rows A..J
        line = [label(row)]
        for col in COLS:                   # inner loop: columns 1..10
            line.append(sg.Text("", size=(2, 1), pad=(1, 1), key=f"-{prefix}-{row}{col}-",
                                justification="center", font=CELL_FONT,
                                background_color=COLOR["empty"]))
        grid.append(line)
    return grid


def menu_board_line(label, key, color):
    """One line on the 'menu board': label ........ $ amount"""
    return [sg.Text(label, font=("Georgia", 11), background_color=COLOR["espresso"],
                    text_color=COLOR["empty"], size=(16, 1)),
            sg.Text("", key=key, font=("Georgia", 13, "bold"), size=(10, 1),
                    justification="right", background_color=COLOR["espresso"],
                    text_color=color)]


def legend_swatch(symbol, fill, text_color, meaning):
    """One row of the KEY panel: a sample cell that looks like the grid, plus its meaning."""
    return [sg.Text(symbol, size=(2, 1), pad=((8, 6), 2), justification="center",
                    font=CELL_FONT, background_color=fill, text_color=text_color),
            sg.Text(meaning, font=("Georgia", 9), background_color=COLOR["card"])]


def build_legend():
    """The KEY / legend panel explaining every color and symbol on both grids."""
    rows = [[sg.Text("KEY", font=("Georgia", 12, "bold"), background_color=COLOR["card"])],
            [sg.Text("Our Shops (left grid)", font=("Georgia", 9, "bold italic"),
                     background_color=COLOR["card"], text_color=COLOR["dim"])]]
    rows.append(legend_swatch("R", COLOR["hq"], COLOR["card"],
                              f"Roastery = our HQ ({ASSET_VALUES['hq']:,} / cell)"))
    rows.append(legend_swatch("W", COLOR["warehouse"], COLOR["card"],
                              f"Bean Warehouse ({ASSET_VALUES['warehouse']:,} / cell)"))
    rows.append(legend_swatch("C", COLOR["store"], COLOR["card"],
                              f"Cafe = store ({ASSET_VALUES['store']:,} / cell)"))
    rows.append(legend_swatch("X", COLOR["breach"], "white", "They hacked one of our shops"))
    rows.append(legend_swatch("•", COLOR["empty"], COLOR["dim"], "They hacked an empty cell"))
    rows.append([sg.Text("Rival Cafe (right grid)", font=("Georgia", 9, "bold italic"),
                         background_color=COLOR["card"], text_color=COLOR["dim"])])
    rows.append(legend_swatch("$", COLOR["breach"], "white", "Breach: we hit a building"))
    rows.append(legend_swatch("•", COLOR["block"], COLOR["dim"], "Block: nothing there"))
    rows.append(legend_swatch("", COLOR["empty"], COLOR["dim"], "Not tried yet"))
    return sg.Column(rows, background_color=COLOR["card"], pad=(6, 6), vertical_alignment="top")


def paint_my_grid(window, assets, opponent_attacks):
    """Color our buildings, then mark every cell the opponent has hacked."""
    for asset_type in assets:
        for building in assets[asset_type]:
            for cell in building:
                window[f"-MY-{cell}-"].update(LETTER[asset_type], text_color=COLOR["card"],
                                              background_color=COLOR[asset_type])
    for cell in opponent_attacks:
        if cell not in ALL_CELLS:
            continue
        key = f"-MY-{cell}-"
        if asset_at(assets, cell) is not None:
            window[key].update("X", text_color="white", background_color=COLOR["breach"])
        else:
            window[key].update("•", text_color=COLOR["dim"])


def paint_hack_grid(window, grid_view):
    """Paint the server's opponent_grid_view: '*' breach, '~' block, '.' unknown."""
    if not grid_view or len(grid_view) != GRID_SIZE:
        return
    for r in range(GRID_SIZE):
        for c in range(GRID_SIZE):
            key = f"-OPP-{ROWS[r]}{COLS[c]}-"
            if grid_view[r][c] == "*":
                window[key].update("$", text_color="white", background_color=COLOR["breach"])
            elif grid_view[r][c] == "~":
                window[key].update("•", text_color=COLOR["dim"], background_color=COLOR["block"])
            else:
                window[key].update("", background_color=COLOR["empty"])


def draw_mug(graph, net):
    """Draw a mug and fill it with coffee in proportion to net damage / $750K."""
    graph.erase()
    left, right, bottom, top = 30, 150, 20, 190
    fill_share = max(0, min(net / WIN_TARGET, 1))
    coffee_top = bottom + (top - bottom - 10) * fill_share
    # coffee, then a thin crema layer on top
    if fill_share > 0:
        graph.draw_rectangle((left, bottom), (right, coffee_top), fill_color=COLOR["mocha"],
                             line_color=COLOR["mocha"])
        graph.draw_rectangle((left, max(bottom, coffee_top - 6)), (right, coffee_top),
                             fill_color=COLOR["latte"], line_color=COLOR["latte"])
    # mug outline and handle
    graph.draw_rectangle((left, bottom), (right, top), line_color=COLOR["espresso"],
                         line_width=4)
    graph.draw_arc((right - 25, 70), (right + 45, 150), 180, -90, style="arc",
                   arc_color=COLOR["espresso"], line_width=4)
    # steam (just wavy lines)
    for x in [60, 90, 120]:
        graph.draw_line((x, top + 8), (x - 6, top + 20), color=COLOR["latte"], width=2)
        graph.draw_line((x - 6, top + 20), (x, top + 32), color=COLOR["latte"], width=2)
    graph.draw_text(f"{fill_share:.0%}", ((left + right) // 2, (bottom + top) // 2),
                    font=("Georgia", 22, "bold"), color=COLOR["card"] if fill_share > 0.5
                    else COLOR["espresso"])
    graph.draw_text("full = we win", ((left + right) // 2, 6), font=("Georgia", 9, "italic"),
                    color=COLOR["dim"])


def order_ticket_lines(my_hacks):
    """Our hack history written like cafe order tickets, newest first."""
    lines = []
    for hack in reversed(my_hacks):
        result = str(hack.get("result", "?")).lower()
        asset_type = hack.get("asset_type")
        turn = hack.get("turn")
        turn_text = f"#{turn:>2}" if isinstance(turn, int) else " # ?"
        if result == "breach" and asset_type in NAMES:
            lines.append(f"{turn_text} {hack['coords']:<4} served! "
                         f"{NAMES[asset_type]} +${ASSET_VALUES[asset_type]:,}")
        elif result == "breach":
            lines.append(f"{turn_text} {hack['coords']:<4} served!")
        elif result == "rehack":
            lines.append(f"{turn_text} {hack['coords']:<4} re-order  -$5,000")
        elif result == "block":
            lines.append(f"{turn_text} {hack['coords']:<4} sold out")
        else:
            lines.append(f"{turn_text} {hack['coords']:<4} {result}")
    return lines


def make_dashboard(team_id, opponent_id, game_id):
    """Build the Coffee House window. Returns the finalized sg.Window."""
    setup_theme()
    rival = opponent_id or "Rival"

    header = [
        sg.Text(TEAM_NAME, font=TITLE_FONT, text_color=COLOR["espresso"]),
        sg.Text(f"  {team_id} vs {rival}   |   Game {game_id}", font=("Georgia", 11),
                text_color=COLOR["dim"]),
        sg.Push(),
        sg.Text("  WAITING FOR RIVAL  ", key="-BADGE-", font=("Georgia", 11, "bold"),
                text_color=COLOR["card"], background_color=COLOR["dim"]),
    ]

    status_line = [sg.Text("Opening the cafe...", key="-STATE-", font=("Georgia", 10, "italic"),
                           text_color=COLOR["mocha"], size=(90, 1))]

    menu_board = sg.Column([
        [sg.Text("TODAY'S MENU", font=("Georgia", 12, "bold"), text_color=COLOR["latte"],
                 background_color=COLOR["espresso"])],
        menu_board_line("Damage dealt", "-SALES-", COLOR["empty"]),
        menu_board_line("Penalties", "-PEN-", "#F5A08C"),
        menu_board_line("Net damage", "-NET-", "#B9E08F"),
        menu_board_line("Damage taken", "-TAKEN-", "#F5A08C"),
        menu_board_line("Net $ per hack", "-EFF-", "#B9E08F"),
        menu_board_line("Hit rate", "-HITRATE-", COLOR["empty"]),
        menu_board_line("Goofs", "-GOOFS-", COLOR["empty"]),
        menu_board_line("Turn", "-TURN-", COLOR["empty"]),
    ], background_color=COLOR["espresso"], pad=(6, 6), vertical_alignment="top")

    mug = sg.Column([
        [sg.Text("RACE TO $750K", font=("Georgia", 10, "bold"), background_color=COLOR["card"])],
        [sg.Graph(canvas_size=(200, 230), graph_bottom_left=(0, 0), graph_top_right=(200, 230),
                  key="-MUG-", background_color=COLOR["card"])],
    ], background_color=COLOR["card"], pad=(6, 6), vertical_alignment="top")

    tickets = sg.Column([
        [sg.Text("ORDER TICKETS (our hacks)", font=("Georgia", 10, "bold"),
                 background_color=COLOR["card"])],
        [sg.Listbox([], key="-TICKETS-", size=(40, 10), font=("Courier", 10),
                    no_scrollbar=True, background_color=COLOR["card"],
                    text_color=COLOR["espresso"])],
        [sg.Text("Their last order:", font=("Georgia", 9, "italic"), background_color=COLOR["card"]),
         sg.Text("none yet", key="-LAST-", font=("Georgia", 10, "bold"), text_color=COLOR["breach"],
                 background_color=COLOR["card"], size=(24, 1))],
    ], background_color=COLOR["card"], pad=(6, 6), vertical_alignment="top")

    my_side = sg.Column(
        [[sg.Text("OUR SHOPS", font=("Georgia", 12, "bold"), background_color=COLOR["card"])]]
        + build_grid("MY"),
        background_color=COLOR["card"], pad=(6, 6), vertical_alignment="top")
    opp_side = sg.Column(
        [[sg.Text(f"RIVAL CAFE: {rival}", font=("Georgia", 12, "bold"),
                  background_color=COLOR["card"])]]
        + build_grid("OPP"),
        background_color=COLOR["card"], pad=(6, 6), vertical_alignment="top")

    layout = [
        header,
        status_line,
        [menu_board, mug, tickets],
        [my_side, opp_side, build_legend()],
        [sg.Push(), sg.Button("Close Shop", key="-EXIT-", font=("Georgia", 11, "bold"))],
    ]
    window = sg.Window(f"{TEAM_NAME} | Supply Chain Showdown", layout, finalize=True,
                       margins=(12, 10))
    draw_mug(window["-MUG-"], 0)
    return window


def set_badge(window, text, color):
    window["-BADGE-"].update(f"  {text}  ", background_color=color)


def refresh_dashboard(window, status, assets, opponent_attacks, my_hacks):
    """Push one /status response (plus our own hack history) onto the dashboard."""
    stats = status.get('your_stats') or {}
    damage = float(stats.get('total_damage_inflicted', 0))
    penalties = float(stats.get('penalties', 0))
    goofs = int(stats.get('goof_count', 0))
    net = max(0, damage - penalties)
    turn = status.get('turn_count')

    window["-SALES-"].update(f"${damage:,.0f}")
    window["-PEN-"].update(f"-${penalties:,.0f}")
    window["-NET-"].update(f"${net:,.0f}")
    window["-TAKEN-"].update(f"${damage_taken(assets, opponent_attacks):,}")
    window["-GOOFS-"].update(f"{goofs} of 5")

    # Damage efficiency: how much net damage each of our hacks earns on average,
    # and what share of our hacks were Breaches.
    hacks_made = len(my_hacks)
    breaches = sum(1 for hack in my_hacks if str(hack.get("result")).lower() == "breach")
    if hacks_made > 0:
        window["-EFF-"].update(f"${net / hacks_made:,.0f}")
        window["-HITRATE-"].update(f"{breaches / hacks_made:.0%} ({breaches}/{hacks_made})")
    else:
        window["-EFF-"].update("-")
        window["-HITRATE-"].update("-")
    window["-TURN-"].update(str(turn if turn is not None else "-"))
    window["-TICKETS-"].update(order_ticket_lines(my_hacks))
    draw_mug(window["-MUG-"], net)

    last = status.get('last_opponent_move')
    if last and last.get('coords'):
        who = last.get('player') or "Rival"
        window["-LAST-"].update(f"{who} hit {last['coords']}: {str(last.get('result', '?')).upper()}")

    paint_my_grid(window, assets, opponent_attacks)
    paint_hack_grid(window, status.get('opponent_grid_view'))


# --- Confetti celebration (runs when the coffee mug hits 100%) ---

CONFETTI_COLORS = ["#C0392B", "#5B8C3A", "#C8A27C", "#6F4E37", "#F1C40F", "#E67E22", "#2E86C1"]
CONFETTI_PIECES = 150
CONFETTI_SECONDS = 6


def start_confetti(main_window):
    """Open a borderless window right on top of the dashboard and fill it with
    confetti pieces. Returns a dictionary holding the window and the pieces."""
    width, height = main_window.size
    x, y = main_window.current_location()
    layout = [[sg.Graph(canvas_size=(width, height), graph_bottom_left=(0, height),
                        graph_top_right=(width, 0), key="-CONFETTI-",
                        background_color=COLOR["bg"], enable_events=True)]]
    window_options = dict(no_titlebar=True, keep_on_top=True, margins=(0, 0),
                          element_padding=(0, 0), location=(x, y), finalize=True)
    try:
        # See-through background where the operating system supports it (Windows);
        # elsewhere it shows as a cream celebration screen for a few seconds.
        confetti_window = sg.Window("Confetti", layout, transparent_color=COLOR["bg"],
                                    **window_options)
    except Exception:
        confetti_window = sg.Window("Confetti", layout, **window_options)

    pieces = []
    for _ in range(CONFETTI_PIECES):
        pieces.append({
            "x": random.uniform(0, width),
            "y": random.uniform(-height, 0),          # start above the top edge
            "speed": random.uniform(4, 11),
            "drift": random.uniform(-2, 2),
            "size": random.randint(5, 11),
            "color": random.choice(CONFETTI_COLORS),
        })
    return {"window": confetti_window, "pieces": pieces, "width": width,
            "height": height, "end_time": time.monotonic() + CONFETTI_SECONDS}


def step_confetti(confetti):
    """Draw ONE frame of falling confetti. Returns False once the show is over
    (time is up or someone clicked it), so the caller can close it."""
    event, _ = confetti["window"].read(timeout=0)
    if event in (sg.WIN_CLOSED, "-CONFETTI-") or time.monotonic() > confetti["end_time"]:
        return False
    graph = confetti["window"]["-CONFETTI-"]
    graph.erase()
    width, height = confetti["width"], confetti["height"]
    for piece in confetti["pieces"]:
        piece["y"] += piece["speed"]
        piece["x"] += piece["drift"]
        if piece["y"] > height:                     # fell off the bottom: drop it again
            piece["y"] = random.uniform(-40, 0)
            piece["x"] = random.uniform(0, width)
        graph.draw_rectangle((piece["x"], piece["y"]),
                             (piece["x"] + piece["size"], piece["y"] + piece["size"] * 0.6),
                             fill_color=piece["color"], line_color=piece["color"])
    graph.draw_text("THE MUG IS FULL! $750K!", (width // 2, height // 2),
                    font=("Georgia", 36, "bold italic"), color=COLOR["espresso"])
    return True


# --- Main Execution Logic ---


def main():

    # Call helper function to parse command-line arguments
    args = handle_command_line()

    # Students, when you run this program, you will do it in one of two ways:
    #
    # During development:
    #    python student_client.py --team-id TEAMID
    #
    # During a tournament:
    #    python student_client.py --team-id TEAMID --opponent-id OPPONENTID
    #
    # Note, however, that there are several other options that can appear on the command line.
    # Ignore these -- they are for use by the instructor only.
    #
    # The code below handles those other options, if they are present.
    # YOUR code for the game loop goes in the "else" near the bottom of the file.

    # Determine server_url: command-line > config file > error
    server_url = args.server_url
    config_file_name = "client_config.json"

    if not server_url:
        try:
            with open(config_file_name, 'r') as f:
                config = json.load(f)
                server_url = config.get("server_url")
        except FileNotFoundError:
            print(f"Client Error: '{config_file_name}' not found. Please provide --server-url or create the config file.")
            return
        except json.JSONDecodeError:
            print(f"Client Error: Invalid JSON in '{config_file_name}'.")
            return

    if not server_url:
        print("Client Error: Server URL not provided via --server-url or found in client_config.json.")
        return

    # Dispatch based on action or default to tournament mode
    if args.action == 'join':
        game_id = do_join(server_url, args.team_id, args.opponent_id)
        if game_id:
            print(f"Client: Successfully joined game with ID: {game_id}")
        else:
            print("Client: Failed to join game.")
    elif args.action == 'place-assets':
        if not args.game_id:
            print("Client Error: --game-id is required for 'place-assets' action.")
            return
        placements_data = None
        if args.placements_file:
            try:
                with open(args.placements_file, 'r') as f:
                    placements_data = json.load(f)
            except FileNotFoundError:
                print(f"Client Error: Placements file '{args.placements_file}' not found.")
                return
            except json.JSONDecodeError:
                print(f"Client Error: Invalid JSON in placements file '{args.placements_file}'.")
                return
        do_place_assets(server_url, args.game_id, args.team_id, placements_data)
    elif args.action == 'hack':
        if not args.game_id:
            print("Client Error: --game-id is required for 'hack' action.")
            return
        do_hack(server_url, args.game_id, args.team_id, args.coords)
    elif args.action == 'status':
        if not args.game_id:
            print("Client Error: --game-id is required for 'status' action.")
            return
        do_get_status(server_url, args.game_id, args.team_id)
    else:
        if not args.team_id:
            print("A Team ID must be supplied to play the game.")
            return

        # Call join and placement exactly once. Do not run multiple clients for
        # the same team simultaneously.
        game_id = do_join(server_url, args.team_id, args.opponent_id)
        if not game_id:
            print("Could not start: join failed.")
            return
        assets = decide_asset_placement()
        if not do_place_assets(server_url, game_id, args.team_id, assets):
            print("Could not start: asset placement failed.")
            return

        # Week 2 dashboard: the Coffee House
        window = make_dashboard(args.team_id, args.opponent_id, game_id)
        paint_my_grid(window, assets, set())

        locally_hacked = set()
        known_breaches = {}       # coord -> asset type for every Breach we've made
        opponent_attacks = set()  # cells we've seen the opponent hack
        my_hacks = []             # one dict per hack, for the order tickets
        next_poll = 0.0
        finished = False
        status_failures = 0
        hack_failures = 0
        last_hacked_turn = None
        autoplay_announced = False
        POLL_INTERVAL = 2.0
        MAX_STATUS_FAILURES = 10
        MAX_HACK_FAILURES = 3

        confetti = None           # the running confetti show, or None
        confetti_shown = False    # only celebrate once per game

        while True:
            # Read faster while confetti is falling so the animation is smooth
            event, _ = window.read(timeout=40 if confetti else GAME_LOOP_TIMEOUT_MS)
            if event in (sg.WIN_CLOSED, "-EXIT-"):
                break

            # --- Confetti: draw one frame each time through the loop ---
            if confetti is not None and not step_confetti(confetti):
                confetti["window"].close()
                confetti = None

            if finished or time.monotonic() < next_poll:
                continue
            next_poll = time.monotonic() + POLL_INTERVAL

            status = do_get_status(server_url, game_id, args.team_id)
            if status is None:
                status_failures += 1
                window['-STATE-'].update(
                    f"Connection problem ({status_failures}/{MAX_STATUS_FAILURES}), retrying...")
                if status_failures >= MAX_STATUS_FAILURES:
                    window['-STATE-'].update("Lost contact with Game Server. Close and restart.")
                    set_badge(window, "OFFLINE", COLOR["breach"])
                    print("Too many failed status requests; stopping.")
                    finished = True
                continue
            status_failures = 0

            state = status.get('game_state', 'unknown')
            my_turn = status.get('is_your_turn', False)
            turn = status.get('turn_count')
            stats = status.get('your_stats') or {}
            damage = float(stats.get('total_damage_inflicted', 0))
            penalties = float(stats.get('penalties', 0))
            goofs = int(stats.get('goof_count', 0))
            on_autoplay = bool(stats.get('on_autoplay', False))
            net_damage = max(0, damage - penalties)
            opponent_grid = status.get('opponent_grid_view')
            opponent_move = status.get('last_opponent_move')

            # Remember every cell the opponent has hacked on us
            if opponent_move and opponent_move.get('coords'):
                opponent_attacks.add(opponent_move['coords'])

            # --- Dashboard updates ---
            if state == 'waiting':
                set_badge(window, "WAITING FOR RIVAL", COLOR["dim"])
                window['-STATE-'].update("Waiting for opponent to join...")
            elif on_autoplay:
                set_badge(window, "AUTOPLAY", COLOR["breach"])
                window['-STATE-'].update("AUTOPLAY: server is playing for us")
            elif state == 'active' and my_turn:
                set_badge(window, "NOW BREWING: YOUR TURN", COLOR["good"])
                window['-STATE-'].update(f"Game status: {state} | Your turn")
            elif state == 'active':
                set_badge(window, "RIVAL'S TURN", COLOR["mocha"])
                window['-STATE-'].update(f"Game status: {state} | Opponent's turn")
            else:
                window['-STATE-'].update(f"Game status: {state}")
            refresh_dashboard(window, status, assets, opponent_attacks, my_hacks)

            # --- Mug is 100% full: confetti time (once) ---
            if net_damage >= WIN_TARGET and not confetti_shown:
                confetti_shown = True
                try:
                    confetti = start_confetti(window)
                except Exception as exc:
                    print(f"Could not start confetti: {exc}")

            # --- Autoplay ---
            if on_autoplay and not autoplay_announced:
                print(f"Autoplay triggered (goofs: {goofs}). Our requests are now ignored.")
                autoplay_announced = True

            # --- Game over ---
            if state == 'finished':
                winner = status.get('winner')
                if winner == 'DRAW':
                    result_text = "GAME OVER: DRAW"
                    set_badge(window, "LAST CALL: DRAW", COLOR["mocha"])
                elif winner == args.team_id:
                    result_text = "GAME OVER: YOU WON!"
                    set_badge(window, "WE WON!", COLOR["good"])
                else:
                    result_text = f"GAME OVER: {winner} won"
                    set_badge(window, "CLOSED: WE LOST", COLOR["breach"])
                window['-STATE-'].update(result_text)
                print(result_text)
                print(f"Final net damage: ${net_damage:,.0f} | Penalties: ${penalties:,.0f} | Goofs: {goofs}")
                finished = True
                continue

            # --- Waiting for opponent: do nothing but keep polling ---
            if state != 'active':
                continue

            # --- Our turn: pick a cell and hack ---
            if my_turn and not on_autoplay and turn != last_hacked_turn:
                coord = decide_hack_coordinates(opponent_grid, locally_hacked, known_breaches)
                if coord is None:
                    print("No unhacked cells left.")
                    continue
                result = do_hack(server_url, game_id, args.team_id, coord)
                if result is not None:
                    locally_hacked.add(coord)
                    last_hacked_turn = turn      # don't hack again this turn
                    hack_failures = 0
                    asset_type = result.get("asset_type")
                    # Record which building type we breached
                    if result.get("result") == "breach":
                        if asset_type in ("hq", "warehouse", "store"):
                            known_breaches[coord] = asset_type
                    # Add an order ticket for the dashboard
                    my_hacks.append({"turn": turn, "coords": coord,
                                     "result": result.get("result", "?"),
                                     "asset_type": asset_type})
                    window["-TICKETS-"].update(order_ticket_lines(my_hacks))
                    window['-STATE-'].update(
                        f"Last hack: {coord}: {result.get('result', '?')} "
                        f"(${result.get('damage_inflicted', 0):,})")
                else:
                    hack_failures += 1
                    locally_hacked.add(coord)    # never retry a cell that errored
                    if hack_failures >= MAX_HACK_FAILURES:
                        print("Hack failed repeatedly; letting the server move for us this turn.")
                        last_hacked_turn = turn
                        hack_failures = 0

        if confetti is not None:
            confetti["window"].close()
        window.close()

if __name__ == "__main__":
    main()
