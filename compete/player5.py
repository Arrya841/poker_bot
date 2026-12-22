"""Range-aware PokerBot.

Idea: equity against a random hand overrates us once the opponent has put
chips in. So every possible opponent holding gets a weight based on what the
opponent did this hand (hands too weak for that action are down-weighted), and
equity is measured by Monte Carlo against that weighted range. Then:

    call  if equity > cost / (pot + cost + bounty_extra) + margin
    raise / bet if equity clears a threshold, sized as a fraction of the pot
    bluff a little, scaled by how often this opponent folds

The numbers in PARAMS were tuned by simulated matches against the bots in compete/.
"""
import random
from itertools import combinations

from engine import Bot, Fold, Check, Call, Raise, evaluate

RANKS = "23456789TJQKA"
DECK = [r + s for r in RANKS for s in "shdc"]

# Preflop all-in equity (x1000) of each starting hand against a random hand.
PREFLOP = {'22':503,'32s':361,'32o':323,'33':538,'42s':368,'42o':332,'43s':386,'43o':349,'44':571,'52s':377,'52o':344,'53s':397,'53o':364,'54s':415,'54o':380,'55':603,'62s':376,'62o':341,'63s':396,'63o':361,'64s':415,'64o':379,'65s':429,'65o':399,'66':633,'72s':383,'72o':345,'73s':400,'73o':365,'74s':418,'74o':386,'75s':434,'75o':403,'76s':456,'76o':422,'77':663,'82s':404,'82o':367,'83s':408,'83o':375,'84s':427,'84o':394,'85s':445,'85o':412,'86s':463,'86o':432,'87s':481,'87o':449,'88':693,'92s':426,'92o':391,'93s':431,'93o':402,'94s':440,'94o':407,'95s':457,'95o':427,'96s':475,'96o':447,'97s':491,'97o':464,'98s':508,'98o':479,'99':719,'T2s':447,'T2o':419,'T3s':456,'T3o':426,'T4s':466,'T4o':436,'T5s':473,'T5o':441,'T6s':489,'T6o':460,'T7s':506,'T7o':479,'T8s':523,'T8o':497,'T9s':539,'T9o':514,'TT':751,'J2s':472,'J2o':444,'J3s':482,'J3o':452,'J4s':491,'J4o':460,'J5s':500,'J5o':473,'J6s':507,'J6o':477,'J7s':523,'J7o':497,'J8s':539,'J8o':515,'J9s':556,'J9o':534,'JTs':576,'JTo':553,'JJ':775,'Q2s':501,'Q2o':473,'Q3s':512,'Q3o':482,'Q4s':518,'Q4o':492,'Q5s':528,'Q5o':500,'Q6s':537,'Q6o':509,'Q7s':543,'Q7o':518,'Q8s':561,'Q8o':537,'Q9s':578,'Q9o':555,'QTs':595,'QTo':571,'QJs':603,'QJo':581,'QQ':800,'K2s':534,'K2o':507,'K3s':540,'K3o':512,'K4s':548,'K4o':520,'K5s':558,'K5o':533,'K6s':567,'K6o':542,'K7s':575,'K7o':552,'K8s':584,'K8o':562,'K9s':601,'K9o':579,'KTs':617,'KTo':598,'KJs':627,'KJo':606,'KQs':635,'KQo':616,'KK':825,'A2s':574,'A2o':550,'A3s':583,'A3o':560,'A4s':591,'A4o':566,'A5s':598,'A5o':577,'A6s':599,'A6o':576,'A7s':610,'A7o':588,'A8s':620,'A8o':599,'A9s':630,'A9o':606,'ATs':646,'ATo':626,'AJs':655,'AJo':636,'AQs':661,'AQo':645,'AKs':671,'AKo':654,'AA':851}

PARAMS = {
    "pre_raise": 0.63,
    "pre_call": 0.3,
    "pre_value": 0.58,
    "post_raise": 0.54,
    "post_call": 0.35,
    "reraise": 0.15,
    "bluff_keep": 0.15,
    "check_cut": 0.8,
    "check_keep": 0.6,
    "value": 0.6,
    "big": 0.82,
    "size_value": 0.85,
    "size_big": 1.0,
    "size_raise": 0.9,
    "size_bluff": 0.7,
    "bluff": 0.15,
    "bluff_raise": 0.06,
    "bluff_floor": 0.25,
    "bounty_boost": 0.04,
    "pre_margin": -0.04,
    "margin": 0.08,
    "stack_margin": 0.04,
    "raise": 0.72
}


def hand_key(cards):
    a, b = sorted(cards, key=lambda c: RANKS.index(c[0]), reverse=True)
    if a[0] == b[0]:
        return a[0] + b[0]
    return a[0] + b[0] + ("s" if a[1] == b[1] else "o")


def _preflop_percentiles():
    """Share of starting-hand combos that are weaker than each hand."""
    combos = [hand_key(c) for c in combinations(DECK, 2)]
    combos.sort(key=PREFLOP.get)
    first, last = {}, {}
    for i, k in enumerate(combos):
        first.setdefault(k, i)
        last[k] = i
    return {k: (first[k] + last[k]) / 2 / len(combos) for k in first}


PREFLOP_PCT = _preflop_percentiles()
COMBO_PCT = {c: PREFLOP_PCT[hand_key(c)] for c in combinations(DECK, 2)}


def strength_percentiles(board, combos):
    """Rank every possible opponent holding by its made hand on this board."""
    scores = [evaluate(list(c) + board) for c in combos]
    order = sorted(range(len(combos)), key=scores.__getitem__)
    pct = [0.0] * len(combos)
    for place, i in enumerate(order):
        pct[i] = place / len(combos)
    return pct


def range_equity(hole, board, combos, weights, iters):
    """Monte Carlo equity against a weighted opponent range."""
    deck = [c for c in DECK if c not in hole and c not in board]
    need = 5 - len(board)
    total = 0.0
    for opp in random.choices(combos, weights=weights, k=iters):
        if need:
            drawn = random.sample(deck, need + 2)
            full = board + [c for c in drawn if c not in opp][:need]
        else:
            full = board
        mine, theirs = evaluate(hole + full), evaluate(list(opp) + full)
        total += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
    return total / iters


class Player(Bot):

    def on_match_start(self, info):
        self.p = dict(PARAMS)
        self.folds = 0
        self.faced = 0
        self._pct = {}

    def on_hand_start(self, state):
        self._pct = {}

    def on_hand_end(self, result):
        # How often does the opponent fold when we bet or raise?
        pending = False
        for _street, who, action, _amount in result.history:
            if who == "me":
                pending = action == "raise"
            elif pending:
                self.faced += 1
                self.folds += action == "fold"
                pending = False

    def get_action(self, state):
        try:
            return self._decide(state)
        except Exception:
            # A crash would disable the bot for the whole match.
            return Check() if Check in state.legal_actions else Fold()

    # -- opponent range ------------------------------------------------

    def _range(self, state):
        p = self.p
        known = set(state.hole_cards) | set(state.board)
        combos = list(combinations([c for c in DECK if c not in known], 2))
        weights = [1.0] * len(combos)
        sizes = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}
        raises_seen = {}
        for street, who, action, _amount in state.history:
            if who != "opp" or action == "fold":
                if action == "raise":
                    raises_seen[street] = raises_seen.get(street, 0) + 1
                continue
            if action == "check":
                if street == "preflop":
                    continue
                cut, keep, above = p["check_cut"], p["check_keep"], True
            else:
                kind = "pre_" if street == "preflop" else "post_"
                cut = p[kind + action]
                if action == "raise" and raises_seen.get(street):
                    cut += p["reraise"]        # a re-raise means more
                keep, above = p["bluff_keep"], False
            if action == "raise":
                raises_seen[street] = raises_seen.get(street, 0) + 1
            if street == "preflop":
                pct = [COMBO_PCT[c] for c in combos]
            else:
                if street not in self._pct:
                    board = state.board[:sizes[street]]
                    self._pct[street] = dict(zip(combos, strength_percentiles(board, combos)))
                pct = [self._pct[street][c] for c in combos]
            for i, x in enumerate(pct):
                if (x > cut) if above else (x < cut):
                    weights[i] *= keep
        return combos, weights

    def _equity(self, state):
        t = state.time_left
        iters = 350 if t > 30 else 200 if t > 15 else 80 if t > 4 else 25
        combos, weights = self._range(state)
        return range_equity(state.hole_cards, state.board, combos, weights, iters)

    # -- decisions -----------------------------------------------------

    def _raise(self, state, fraction):
        pot = state.pot + state.cost_to_call
        total = state.my_bet + state.cost_to_call + int(round(fraction * pot))
        return Raise(max(state.min_raise, min(state.max_raise, total)))

    def _decide(self, state):
        p = self.p
        legal = state.legal_actions
        equity = self._equity(state)
        can_raise = Raise in legal
        preflop = not state.board
        fold_rate = (self.folds + 2) / (self.faced + 6)
        bluff_scale = max(0.0, fold_rate - p["bluff_floor"]) * 3
        boost = p["bounty_boost"] if state.bounty_hit else 0.0
        cost = state.cost_to_call

        if cost == 0:
            if can_raise:
                if equity > p["pre_value" if preflop else "value"] - boost:
                    big = equity > p["big"]
                    return self._raise(state, p["size_big" if big else "size_value"])
                if random.random() < p["bluff"] * bluff_scale:
                    return self._raise(state, p["size_bluff"])
            return Check()

        # Extra chips we collect if we win with our bounty card showing.
        extra = 0.25 * (state.pot + cost) + 10 if state.bounty_hit else 0
        price = cost / (state.pot + cost + extra)
        committed = cost / max(1, state.my_stack)

        if can_raise and equity > p["pre_raise" if preflop else "raise"] - boost:
            return self._raise(state, p["size_raise"])
        margin = p["pre_margin" if preflop else "margin"] + p["stack_margin"] * min(1.0, committed)
        if Call in legal and equity > price + margin:
            return Call()
        if can_raise and committed < 0.2 and random.random() < p["bluff_raise"] * bluff_scale:
            return self._raise(state, p["size_bluff"])
        return Fold()
