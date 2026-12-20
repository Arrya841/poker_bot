"""
PokerBots Challenge - game engine.

DO NOT MODIFY THIS FILE. The arena uses exactly this engine.

Run a match from this folder:
    python engine.py                                   # player.py vs built-in random_bot
    python engine.py --opponent trial_bot_1.py         # player.py vs one of your trial bots
    python engine.py --bot a.py --opponent b.py        # any two bot files
    python engine.py --duplicate --seed 7 --log run.txt

Game: heads-up (1 vs 1) No-Limit Texas Hold'em with the Bounty twist.
"""

import argparse
import importlib.util
import os
import random
import sys
import time
import traceback

# ---------------------------------------------------------------------------
# Game constants
# ---------------------------------------------------------------------------

NUM_HANDS = 500
STARTING_STACK = 400
SMALL_BLIND = 2
BIG_BLIND = 4
BOUNTY_EVERY = 25          # bounty ranks are re-drawn on hands 1, 26, 51, ...
BOUNTY_MULTIPLIER = 1.5
BOUNTY_BONUS = 10
TIME_BANK = 60.0          # seconds of thinking time per bot per match
INIT_LIMIT = 5.0           # seconds allowed for __init__ + on_match_start

# Used by the organisers' arena to detect a bot stuck inside one call.
_CURRENT_CALL = None       # (bot name, start time, time bank left at start) while a bot is thinking
_CURRENT_HAND = 0

RANKS = "23456789TJQKA"
SUITS = "shdc"
STREETS = ("preflop", "flop", "turn", "river")


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

class Fold:
    def __repr__(self):
        return "Fold()"


class Check:
    def __repr__(self):
        return "Check()"


class Call:
    def __repr__(self):
        return "Call()"


class Raise:
    """Raise(amount): amount is your TOTAL bet on this street after raising."""

    def __init__(self, amount):
        self.amount = amount

    def __repr__(self):
        return f"Raise({self.amount})"


# ---------------------------------------------------------------------------
# Bot base class
# ---------------------------------------------------------------------------

class Bot:
    """Base class for every bot. Your Player class must inherit from this."""

    def on_match_start(self, info):
        pass

    def on_hand_start(self, state):
        pass

    def get_action(self, state):
        raise NotImplementedError("Your Player class must implement get_action")

    def on_hand_end(self, result):
        pass


class Info:
    """Passed to on_match_start: the fixed settings of the match."""

    def __init__(self):
        self.num_hands = NUM_HANDS
        self.starting_stack = STARTING_STACK
        self.small_blind = SMALL_BLIND
        self.big_blind = BIG_BLIND
        self.bounty_every = BOUNTY_EVERY
        self.time_bank = TIME_BANK

    def __repr__(self):
        return f"Info({vars(self)})"


class GameState:
    """Everything your bot can see when it is asked to act."""

    def __repr__(self):
        return f"GameState({vars(self)})"


class HandResult:
    """Passed to on_hand_end after every hand."""

    def __repr__(self):
        return f"HandResult({vars(self)})"


# ---------------------------------------------------------------------------
# Hand evaluation (pure Python, no packages needed)
# ---------------------------------------------------------------------------

_RANK_VALUE = {r: i for i, r in enumerate(RANKS, start=2)}
_SUIT_INDEX = {s: i for i, s in enumerate(SUITS)}
_CATEGORY_NAMES = (
    "High Card", "One Pair", "Two Pair", "Three of a Kind", "Straight",
    "Flush", "Full House", "Four of a Kind", "Straight Flush",
)


def _build_straight_table():
    table = [0] * (1 << 15)
    for bits in range(1 << 15):
        b = bits | 2 if bits & (1 << 14) else bits  # ace can play low
        for high in range(14, 4, -1):
            mask = 0b11111 << (high - 4)
            if b & mask == mask:
                table[bits] = high
                break
    return table


_STRAIGHT_HIGH = _build_straight_table()


def _parse(card):
    try:
        return _RANK_VALUE[card[0]], _SUIT_INDEX[card[1]]
    except (KeyError, IndexError, TypeError):
        raise ValueError(f"Invalid card: {card!r}. Use strings like 'As', 'Td', '7c'.")


def _score(cards):
    """cards: list of (rank, suit) tuples, 5 to 7 of them. Higher score = better hand."""
    counts = [0] * 15
    suit_bits = [0, 0, 0, 0]
    suit_counts = [0, 0, 0, 0]
    rank_bits = 0
    for r, s in cards:
        counts[r] += 1
        suit_counts[s] += 1
        suit_bits[s] |= 1 << r
        rank_bits |= 1 << r

    flush_bits = 0
    for s in range(4):
        if suit_counts[s] >= 5:
            flush_bits = suit_bits[s]
            sf = _STRAIGHT_HIGH[flush_bits]
            if sf:
                return (8 << 20) | sf
            break

    quad = trip = 0
    trips2 = 0
    pairs = []
    singles = []
    for r in range(14, 1, -1):
        c = counts[r]
        if c == 4:
            quad = r
        elif c == 3:
            if trip:
                trips2 = trips2 or r
            else:
                trip = r
        elif c == 2:
            pairs.append(r)
        elif c == 1:
            singles.append(r)

    if quad:
        kicker = max([r for r in range(14, 1, -1) if counts[r] and r != quad] or [0])
        return (7 << 20) | (quad << 4) | kicker
    if trip and (trips2 or pairs):
        pair = max(trips2, pairs[0] if pairs else 0)
        return (6 << 20) | (trip << 4) | pair
    if flush_bits:
        top = [r for r in range(14, 1, -1) if flush_bits & (1 << r)][:5]
        return (5 << 20) | (top[0] << 16) | (top[1] << 12) | (top[2] << 8) | (top[3] << 4) | top[4]
    st = _STRAIGHT_HIGH[rank_bits]
    if st:
        return (4 << 20) | st
    if trip:
        k = singles[:2]
        return (3 << 20) | (trip << 8) | (k[0] << 4) | k[1]
    if len(pairs) >= 2:
        p1, p2 = pairs[0], pairs[1]
        rest = [r for r in range(14, 1, -1) if counts[r] and r != p1 and r != p2]
        return (2 << 20) | (p1 << 8) | (p2 << 4) | rest[0]
    if pairs:
        p = pairs[0]
        k = singles[:3]
        return (1 << 20) | (p << 12) | (k[0] << 8) | (k[1] << 4) | k[2]
    k = singles[:5]
    return (k[0] << 16) | (k[1] << 12) | (k[2] << 8) | (k[3] << 4) | k[4]


def evaluate(cards):
    """Score of the best 5-card hand among 5 to 7 cards, e.g. evaluate(['As','Kd','Qh','Jc','Ts']).
    Higher is better. Equal scores mean equal hands."""
    if not 5 <= len(cards) <= 7:
        raise ValueError("evaluate() needs between 5 and 7 cards")
    return _score([_parse(c) for c in cards])


def hand_name(cards):
    """Readable name of the best hand among 5 to 7 cards, e.g. 'Two Pair'."""
    return _CATEGORY_NAMES[evaluate(cards) >> 20]


_FULL_DECK = [r + s for r in RANKS for s in SUITS]
_PARSED = {c: _parse(c) for c in _FULL_DECK}


def estimate_equity(hole, board, iters=200):
    """Estimated probability (0.0 to 1.0) that `hole` beats ONE random opponent hand
    at showdown, given the board so far. Ties count as half a win. Monte Carlo simulation."""
    known = set(hole) | set(board)
    if len(known) != len(hole) + len(board):
        raise ValueError("estimate_equity(): duplicate cards in hole/board")
    deck = [_PARSED[c] for c in _FULL_DECK if c not in known]
    mine = [_PARSED[c] for c in hole]
    shared = [_PARSED[c] for c in board]
    need = 5 - len(shared)
    sample = random.sample
    score = _score
    total = 0.0
    for _ in range(iters):
        drawn = sample(deck, 2 + need)
        full_board = shared + drawn[2:]
        a = score(mine + full_board)
        b = score(drawn[:2] + full_board)
        if a > b:
            total += 1.0
        elif a == b:
            total += 0.5
    return total / iters if iters > 0 else 0.0


# ---------------------------------------------------------------------------
# Built-in random bot
# ---------------------------------------------------------------------------

class RandomBot(Bot):
    """Picks a random legal action. Used to check that your setup works."""

    def __init__(self):
        self.rng = random.Random()

    def get_action(self, state):
        action = self.rng.choice(sorted(state.legal_actions, key=lambda a: a.__name__))
        if action is Raise:
            high = min(state.max_raise, state.min_raise * 3)
            return Raise(self.rng.randint(state.min_raise, max(state.min_raise, high)))
        return action()


# ---------------------------------------------------------------------------
# Loading bots
# ---------------------------------------------------------------------------

_load_counter = 0


def load_bot_class(spec):
    """spec is 'random_bot' or a path to a .py file that defines class Player."""
    global _load_counter
    if spec == "random_bot":
        return RandomBot, "random_bot"
    path = os.path.abspath(spec)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Bot file not found: {spec}")
    folder = os.path.dirname(path)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    _load_counter += 1
    module_name = f"_bot_{_load_counter}_{os.path.splitext(os.path.basename(path))[0]}"
    module_spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    if not hasattr(module, "Player"):
        raise AttributeError(f"{spec} does not define a class called Player")
    return module.Player, os.path.splitext(os.path.basename(path))[0]


# ---------------------------------------------------------------------------
# Match engine
# ---------------------------------------------------------------------------

class _Seat:
    """Engine-side wrapper around one bot: timing, errors, bankroll."""

    def __init__(self, name, bot_class, log):
        self.name = name
        self.bankroll = 0
        self.time_left = TIME_BANK
        self.disabled = None        # reason string once the bot is switched to auto check/fold
        self.illegal = 0
        self.hands_won = 0
        self.bounty_wins = 0
        self.log = log
        self.bot = None
        start = time.perf_counter()
        try:
            self.bot = bot_class()
            self.bot.on_match_start(Info())
        except Exception:
            self._disable("crashed during setup", traceback.format_exc())
            return
        used = time.perf_counter() - start
        if used > INIT_LIMIT:
            self._disable(f"setup took {used:.1f}s (limit {INIT_LIMIT:.0f}s)")

    def _disable(self, reason, details=""):
        if self.disabled is None:
            self.disabled = reason
            self.log(f"!! {self.name}: {reason}. Auto check/fold for the rest of the match.")
            if details:
                self.log(details.rstrip())

    def call(self, method, arg):
        """Call a bot method with time accounting. Returns (ok, value)."""
        global _CURRENT_CALL
        if self.disabled:
            return False, None
        start = time.perf_counter()
        _CURRENT_CALL = (self.name, start, self.time_left)
        try:
            value = getattr(self.bot, method)(arg)
        except Exception:
            _CURRENT_CALL = None
            self.time_left -= time.perf_counter() - start
            self._disable(f"crashed in {method}", traceback.format_exc())
            return False, None
        _CURRENT_CALL = None
        self.time_left -= time.perf_counter() - start
        if self.time_left <= 0:
            self.time_left = 0.0
            self._disable("ran out of time bank")
            return False, None
        return True, value


def make_deals(seed, num_hands):
    """Cards and bounty ranks for every hand, fixed by the seed (used for duplicate matches)."""
    rng = random.Random(seed)
    deals = []
    bounties = None
    for i in range(num_hands):
        if i % BOUNTY_EVERY == 0:
            bounties = (rng.choice(RANKS), rng.choice(RANKS))
        deck = _FULL_DECK[:]
        rng.shuffle(deck)
        deals.append({
            "hole": (deck[0:2], deck[2:4]),
            "board": deck[4:9],
            "bounty": bounties,
        })
    return deals


def _bounty_hits(rank, hole, board):
    return any(c[0] == rank for c in hole) or any(c[0] == rank for c in board)


def play_match(spec_a, spec_b, seed=None, num_hands=NUM_HANDS, log_file=None, names=None,
               disable_at=None):
    """Play one match. spec_a sits in seat 0, spec_b in seat 1.
    names: optional (name_a, name_b) labels.
    disable_at: optional {seat: hand_number}; that seat is switched to auto check/fold from that
    hand on (used by the arena when a bot got stuck in an endless loop).
    Returns a dict with each seat's name, bankroll and stats."""
    if seed is None:
        seed = random.randrange(1, 10**9)
    lines = []

    def log(text):
        lines.append(text)

    class_a, name_a = load_bot_class(spec_a)
    class_b, name_b = load_bot_class(spec_b)
    if names:
        name_a, name_b = names
    elif name_a == name_b:
        name_a, name_b = name_a + " (A)", name_b + " (B)"
    log(f"Match: {name_a} vs {name_b} | hands {num_hands} | seed {seed}")
    seats = [_Seat(name_a, class_a, log), _Seat(name_b, class_b, log)]
    deals = make_deals(seed, num_hands)

    global _CURRENT_HAND
    for hand_index in range(num_hands):
        _CURRENT_HAND = hand_index + 1
        for seat, hand in (disable_at or {}).items():
            if hand_index + 1 >= hand:
                seats[seat]._disable("got stuck and ran out of time bank")
        _play_hand(hand_index, deals[hand_index], seats, log)

    if log_file:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n\n")

    return {
        "seed": seed,
        "players": [
            {
                "name": s.name,
                "bankroll": s.bankroll,
                "hands_won": s.hands_won,
                "bounty_wins": s.bounty_wins,
                "illegal": s.illegal,
                "time_used": TIME_BANK - s.time_left,
                "status": s.disabled or "OK",
            }
            for s in seats
        ],
    }


def _play_hand(hand_index, deal, seats, log):
    hand_number = hand_index + 1
    button = hand_index % 2              # button posts the small blind
    other = 1 - button
    holes = deal["hole"]
    full_board = deal["board"]
    bounty = deal["bounty"]

    stacks = [STARTING_STACK, STARTING_STACK]
    bets = [0, 0]                        # chips put in on the current street
    contrib = [0, 0]                     # chips put in during the whole hand
    history = []
    board = []

    def put(seat, amount):
        amount = min(amount, stacks[seat])
        stacks[seat] -= amount
        bets[seat] += amount
        contrib[seat] += amount

    put(button, SMALL_BLIND)
    put(other, BIG_BLIND)
    log(f"--- Hand {hand_number} | button: {seats[button].name} | "
        f"bounties: {seats[0].name}={bounty[0]}, {seats[1].name}={bounty[1]}")
    log(f"{seats[0].name} {holes[0][0]} {holes[0][1]} | {seats[1].name} {holes[1][0]} {holes[1][1]}")

    def make_state(seat, street, legal=frozenset(), min_raise=0, max_raise=0):
        opp = 1 - seat
        st = GameState()
        st.hand_number = hand_number
        st.street = street
        st.hole_cards = list(holes[seat])
        st.board = list(board)
        st.my_bounty = bounty[seat]
        st.bounty_hit = _bounty_hits(bounty[seat], holes[seat], board)
        st.is_button = seat == button
        st.pot = contrib[0] + contrib[1]
        st.my_stack = stacks[seat]
        st.opp_stack = stacks[opp]
        st.my_bet = bets[seat]
        st.opp_bet = bets[opp]
        st.cost_to_call = max(0, bets[opp] - bets[seat])
        st.legal_actions = set(legal)
        st.min_raise = min_raise
        st.max_raise = max_raise
        st.history = [(s, "me" if p == seat else "opp", a, amt) for (s, p, a, amt) in history]
        st.bankroll = seats[seat].bankroll
        st.time_left = max(0.0, seats[seat].time_left)
        return st

    for seat in (0, 1):
        seats[seat].call("on_hand_start", make_state(seat, "preflop"))

    folded = None
    for street_index, street in enumerate(STREETS):
        if street_index > 0:
            board = full_board[: 2 + street_index]
            bets = [0, 0]
            log(f"{street}: {' '.join(board)}")
        if stacks[0] == 0 or stacks[1] == 0:
            continue                      # someone is all-in: just deal the cards out

        to_act = button if street == "preflop" else other
        max_bet = max(bets)
        last_increment = BIG_BLIND
        acted = [False, False]

        while True:
            done = all(stacks[p] == 0 or (acted[p] and bets[p] == max_bet) for p in (0, 1))
            if done or (stacks[to_act] == 0):
                if done:
                    break
                to_act = 1 - to_act
                continue
            p, opp = to_act, 1 - to_act
            cost = max_bet - bets[p]
            legal = {Fold, Call} if cost > 0 else {Check}
            can_raise = stacks[p] > cost and stacks[opp] > 0
            min_r = max_r = 0
            if can_raise:
                legal.add(Raise)
                max_r = bets[p] + stacks[p]
                min_r = min(max_bet + last_increment, max_r)

            ok, action = seats[p].call("get_action", make_state(p, street, legal, min_r, max_r))
            action = _validate(action if ok else None, legal, min_r, max_r, seats[p], ok, log)

            if isinstance(action, Fold):
                history.append((street, p, "fold", 0))
                log(f"{seats[p].name} folds")
                folded = p
                break
            if isinstance(action, Check):
                history.append((street, p, "check", 0))
                log(f"{seats[p].name} checks")
            elif isinstance(action, Call):
                put(p, cost)
                history.append((street, p, "call", bets[p]))
                log(f"{seats[p].name} calls {bets[p]}")
            else:
                amount = int(action.amount)
                verb = "bets" if max_bet == 0 else "raises to"
                increment = amount - max_bet
                put(p, amount - bets[p])
                if increment >= last_increment:
                    last_increment = increment
                max_bet = bets[p]
                acted = [False, False]
                history.append((street, p, "raise", bets[p]))
                log(f"{seats[p].name} {verb} {bets[p]}")
            acted[p] = True
            to_act = opp

        if folded is not None:
            break

    # Return any uncalled chips so both contributions are equal.
    if folded is None and contrib[0] != contrib[1]:
        big = 0 if contrib[0] > contrib[1] else 1
        extra = contrib[big] - contrib[1 - big]
        contrib[big] -= extra
        stacks[big] += extra

    showdown = folded is None
    if folded is not None:
        winner = 1 - folded
    else:
        board = full_board
        s0 = evaluate(holes[0] + board)
        s1 = evaluate(holes[1] + board)
        winner = 0 if s0 > s1 else 1 if s1 > s0 else None
        log(f"showdown: {seats[0].name} {hand_name(holes[0] + board)}, "
            f"{seats[1].name} {hand_name(holes[1] + board)}")

    deltas = [0, 0]
    bounty_won = [False, False]
    if winner is not None:
        loser = 1 - winner
        gain = contrib[loser]
        if _bounty_hits(bounty[winner], holes[winner], board):
            gain = int(BOUNTY_MULTIPLIER * contrib[loser]) + BOUNTY_BONUS
            bounty_won[winner] = True
            seats[winner].bounty_wins += 1
        deltas[winner] = gain
        deltas[loser] = -gain
        seats[winner].hands_won += 1
        log(f"{seats[winner].name} wins {gain}" + (" (bounty!)" if bounty_won[winner] else ""))
    else:
        log("split pot")

    for seat in (0, 1):
        seats[seat].bankroll += deltas[seat]
    for seat in (0, 1):
        opp = 1 - seat
        res = HandResult()
        res.hand_number = hand_number
        res.my_delta = deltas[seat]
        res.my_bounty_hit = bounty_won[seat]
        res.opp_bounty_hit = bounty_won[opp]
        res.opp_hole_cards = list(holes[opp]) if showdown else None
        res.board = list(board)
        res.history = [(s, "me" if p == seat else "opp", a, amt) for (s, p, a, amt) in history]
        res.bankroll = seats[seat].bankroll
        seats[seat].call("on_hand_end", res)


def _validate(action, legal, min_r, max_r, seat, ok, log):
    """Turn whatever the bot returned into a legal action."""
    fallback = Check() if Check in legal else Fold()
    if not ok:
        return fallback
    valid = False
    if isinstance(action, Raise):
        amt = action.amount
        valid = (Raise in legal and isinstance(amt, (int, float)) and not isinstance(amt, bool)
                 and amt == int(amt) and min_r <= amt <= max_r)
    elif isinstance(action, (Fold, Check, Call)):
        valid = type(action) in legal
    if valid:
        return action
    seat.illegal += 1
    log(f"!! {seat.name}: illegal action {action!r} (legal: "
        f"{sorted(a.__name__ for a in legal)}, raise range {min_r}-{max_r}). Using {fallback!r}.")
    return fallback


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def _print_match(title, result):
    print(f"\n{title} (seed {result['seed']})")
    print(f"  {'Bot':<22}{'Bankroll':>10}{'Hands won':>11}{'Bounty wins':>13}"
          f"{'Illegal':>9}{'Time used':>11}  Status")
    for p in result["players"]:
        print(f"  {p['name']:<22}{p['bankroll']:>+10}{p['hands_won']:>11}{p['bounty_wins']:>13}"
              f"{p['illegal']:>9}{p['time_used']:>10.1f}s  {p['status']}")


def main():
    parser = argparse.ArgumentParser(description="PokerBots Challenge engine")
    parser.add_argument("--bot", default="player.py", help="bot file in seat 1 (default: player.py)")
    parser.add_argument("--opponent", default="random_bot",
                        help="bot file in seat 2, or random_bot (default: random_bot)")
    parser.add_argument("--hands", type=int, default=NUM_HANDS, help="hands per match (default: 500)")
    parser.add_argument("--seed", type=int, default=None, help="fix the shuffle to repeat a run")
    parser.add_argument("--log", default=None, help="write every action to this text file")
    parser.add_argument("--duplicate", action="store_true",
                        help="also replay the same cards with seats swapped")
    args = parser.parse_args()

    if args.log and os.path.exists(args.log):
        os.remove(args.log)
    seed = args.seed if args.seed is not None else random.randrange(1, 10**9)

    first = play_match(args.bot, args.opponent, seed, args.hands, args.log)
    _print_match("Match 1", first)
    if args.duplicate:
        labels = (first["players"][1]["name"], first["players"][0]["name"])
        second = play_match(args.opponent, args.bot, seed, args.hands, args.log, names=labels)
        _print_match("Match 2 (same cards, seats swapped)", second)
        a, b = first["players"]
        b2, a2 = second["players"]
        print("\nPairing total (match 1 + match 2)")
        print(f"  {a['name']:<22}{a['bankroll'] + a2['bankroll']:>+10}")
        print(f"  {b['name']:<22}{b['bankroll'] + b2['bankroll']:>+10}")
    if args.log:
        print(f"\nFull log written to {args.log}")


if __name__ == "__main__":
    # Re-import this file as the module "engine" so bots that do
    # `from engine import ...` share the same classes as the engine.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import engine
    engine.main()
