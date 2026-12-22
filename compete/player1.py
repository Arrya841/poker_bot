"""
FinDECK PokerBots - player.py

Strategy in one paragraph
-------------------------
Every decision starts from EQUITY (win chance vs a random hand, Monte Carlo).
When the opponent bets, equity is DISCOUNTED because bettors hold better than
random hands. A call is made only if its expected value beats folding, and that
EV includes the BOUNTY (1.5x + 10 when a bounty hits, ours or theirs).
With strong hands we bet for value with real sizes. With weak hands, when the
opponent shows weakness (checks or bets small), we sometimes BLUFF, more often
if they fold a lot and less often if they do not. Everything is wrapped in a
safety net so the bot never crashes, never returns an illegal action, and
never runs out of time.
"""

import random
import time

from engine import Bot, Fold, Check, Call, Raise, estimate_equity

# ----------------------------------------------------------------------------
# Tunable parameters (kept together so they are easy to test and explain)
# ----------------------------------------------------------------------------
DISCOUNT_PER_POT = 0.12     # equity lost per 1.0 of (bet / pot) when facing a bet
DISCOUNT_CAP = 1.5          # bet/pot ratio beyond which the discount stops growing

OPEN_RAISE_EQ = 0.60        # pre-flop: raise to 3 big blinds with at least this equity
PREFLOP_RERAISE_EQ = 0.74   # pre-flop: re-raise a raise with at least this adjusted equity
POSTFLOP_RERAISE_EQ = 0.78  # post-flop: raise a bet with at least this adjusted equity
BOUNTY_BUMP = 0.04          # when our bounty has hit, value-bet this much earlier

BLUFF_BASE = 0.12           # base bluff frequency
BLUFF_MAX_EQ = 0.35         # only bluff with hands weaker than this
BLUFF_SMALL_BET = 0.35      # an opponent bet/pot ratio below this counts as "small"
BLUFF_MAX_STACK_FRAC = 0.5  # never risk more than this share of our remaining stack
BLUFF_MIN_SAMPLE = 20       # raises needed before we trust the opponent's fold rate


class Player(Bot):

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def __init__(self):
        self._init_defaults()

    def _init_defaults(self):
        self.start_stack = 400
        self.num_hands = 500
        self.big_blind = 4
        self.sec_per_iter = 0.00005       # measured and updated during the match
        # opponent model (all counts are within this match only)
        self.opp_raises = 0
        self.opp_calls = 0
        self.opp_checks = 0
        self.opp_folds = 0
        self.my_raises_answered = 0       # our raises the opponent has responded to
        self.my_raises_folded = 0         # ...and how many of those they folded to

    def on_match_start(self, info):
        self._init_defaults()
        self.start_stack = info.starting_stack
        self.num_hands = info.num_hands
        self.big_blind = info.big_blind

    def on_hand_start(self, state):
        pass

    # ------------------------------------------------------------------
    # Main entry point: never crashes, never returns an illegal action
    # ------------------------------------------------------------------
    def get_action(self, state):
        try:
            action = self._decide(state)
        except Exception:
            action = None
        return self._legalize(action, state)

    def _legalize(self, action, state):
        legal = state.legal_actions
        fallback = Check() if Check in legal else Fold()
        if action is None:
            return fallback
        if isinstance(action, Raise):
            if Raise not in legal:
                return Call() if Call in legal else fallback
            try:
                amount = int(round(action.amount))
            except Exception:
                return fallback
            amount = max(state.min_raise, min(state.max_raise, amount))
            return Raise(amount)
        if type(action) in legal:
            return action
        return fallback

    # ------------------------------------------------------------------
    # Decision logic
    # ------------------------------------------------------------------
    def _decide(self, state):
        eq = self._equity(state)
        facing = state.cost_to_call
        legal = state.legal_actions

        # Equity against a random hand is too optimistic when they bet.
        adj = eq - self._discount(state) if facing > 0 else eq

        # 1. Bluff when the opponent shows weakness
        bluff = self._try_bluff(state, eq)
        if bluff is not None:
            return bluff

        # 2. Nothing to pay: bet for value or check
        if facing == 0:
            if Raise in legal:
                value = self._value_bet(state, eq)
                if value is not None:
                    return value
            return Check()

        # 3. Facing a bet: raise for value with a very strong hand
        if Raise in legal:
            value = self._value_raise(state, eq, adj)
            if value is not None:
                return value

        # 4. Otherwise call only if calling beats folding (bounty included)
        if self._call_is_profitable(state, adj):
            return Call()
        return Fold()

    # ------------------------------------------------------------------
    # Equity and time management
    # ------------------------------------------------------------------
    def _equity(self, state):
        hands_left = max(1, self.num_hands - state.hand_number + 1)
        decisions_left = hands_left * 2.5
        budget = max(0.0, state.time_left - 3.0) * 0.85 / decisions_left
        iters = int(budget / self.sec_per_iter) if self.sec_per_iter > 0 else 200
        iters = max(15, min(300, iters))

        t0 = time.perf_counter()
        eq = estimate_equity(state.hole_cards, state.board, iters=iters)
        dt = time.perf_counter() - t0
        self.sec_per_iter = 0.8 * self.sec_per_iter + 0.2 * (dt / iters)
        return eq

    def _discount(self, state):
        facing = state.cost_to_call
        ratio = facing / max(1, state.pot - facing)          # bet size relative to pot
        d = DISCOUNT_PER_POT * min(ratio, DISCOUNT_CAP)
        # An opponent who raises constantly bets with many weak hands, so
        # a bet from them says less about hand strength.
        n = self.opp_raises + self.opp_calls + self.opp_checks
        if n >= 30 and self.opp_raises / n > 0.40:
            d *= 0.6
        return d

    # ------------------------------------------------------------------
    # Bounty-aware expected value of calling vs folding
    # ------------------------------------------------------------------
    @staticmethod
    def _bounty_amount(x):
        return int(1.5 * x) + 10

    def _p_opp_bounty(self, state, cards_to_come):
        """Chance the opponent's (unknown, uniform) bounty rank is in their hand
        or on the board, counting `cards_to_come` unseen cards still to arrive."""
        board_ranks = len({c[0] for c in state.board})
        p_board = board_ranks / 13.0
        unseen = max(1, 52 - 2 - len(state.board))
        p_miss_one = 1.0 - 4.0 / unseen
        p_hit_rest = 1.0 - max(0.0, p_miss_one) ** cards_to_come
        return p_board + (1.0 - p_board) * p_hit_rest

    def _p_my_bounty_final(self, state):
        if state.bounty_hit:
            return 1.0
        unseen = max(1, 52 - 2 - len(state.board))
        cards_left = 5 - len(state.board)
        return 1.0 - (1.0 - 4.0 / unseen) ** cards_left

    def _call_is_profitable(self, state, eq):
        cost = min(state.cost_to_call, state.my_stack)
        my_in = self.start_stack - state.my_stack
        opp_in = self.start_stack - state.opp_stack
        my_after = my_in + cost
        opp_eff = min(opp_in, my_after)          # unmatched chips are returned

        # If we win: they pay what they put in (+ bounty bonus if ours hits)
        p_me = self._p_my_bounty_final(state)
        win = (1 - p_me) * opp_eff + p_me * self._bounty_amount(opp_eff)

        # If we lose: we pay what we put in (+ bonus if theirs hits)
        cards_left = 5 - len(state.board)
        p_opp = self._p_opp_bounty(state, 2 + cards_left)
        lose = (1 - p_opp) * my_after + p_opp * self._bounty_amount(my_after)

        ev_call = eq * win - (1 - eq) * lose

        # If we fold now they win the pot, and their bounty pays if it has hit
        p_opp_now = self._p_opp_bounty(state, 2)
        ev_fold = -((1 - p_opp_now) * my_in + p_opp_now * self._bounty_amount(my_in))
        if my_in == 0:
            ev_fold = 0.0
        return ev_call > ev_fold

    # ------------------------------------------------------------------
    # Value betting
    # ------------------------------------------------------------------
    def _value_bet(self, state, eq):
        bump = BOUNTY_BUMP if state.bounty_hit else 0.0
        if state.street == "preflop":
            # Big blind with the option: raise strong hands to 3 big blinds
            if eq >= OPEN_RAISE_EQ + 0.02 - bump:
                return Raise(3 * self.big_blind)
            return None
        if eq >= 0.78 - bump:
            frac = 0.80
        elif eq >= 0.65 - bump:
            frac = 0.55
        elif eq >= 0.58 - bump:
            frac = 0.33
        else:
            return None
        return Raise(state.my_bet + int(frac * state.pot))

    def _value_raise(self, state, eq, adj):
        bump = BOUNTY_BUMP if state.bounty_hit else 0.0
        mine = self._count(state, "me", "raise")
        if state.street == "preflop":
            if state.opp_bet <= self.big_blind:
                # They only posted / completed the blind: open-raise strong hands
                if eq >= OPEN_RAISE_EQ - bump and mine == 0:
                    return Raise(3 * self.big_blind)
                return None
            if adj >= PREFLOP_RERAISE_EQ - bump and mine == 0:
                return Raise(3 * state.opp_bet)
            return None
        # Post-flop: one value raise per street, no endless raising wars
        mine_street = self._count(state, "me", "raise", street=state.street)
        if adj >= POSTFLOP_RERAISE_EQ - bump and mine_street == 0:
            pot_after_call = state.pot + state.cost_to_call
            return Raise(state.opp_bet + int(0.75 * pot_after_call))
        return None

    # ------------------------------------------------------------------
    # Bluffing (when the opponent bets small or checks)
    # ------------------------------------------------------------------
    def _fold_rate(self):
        # Laplace-style estimate with a prior of 40% folds worth 5 observations
        return (self.my_raises_folded + 2.0) / (self.my_raises_answered + 5.0)

    def _try_bluff(self, state, eq):
        if state.street == "preflop" or Raise not in state.legal_actions:
            return None
        if eq >= BLUFF_MAX_EQ:
            return None                                   # keep showdown value
        facing = state.cost_to_call

        # The opponent must look weak: they checked, or made a small bet
        if facing == 0:
            if self._count(state, "opp", "check", street=state.street) == 0:
                return None                               # we act first: no information
        else:
            ratio = facing / max(1, state.pot - facing)
            if ratio > BLUFF_SMALL_BET:
                return None                               # a big bet means strength
        if self._count(state, "me", "raise", street=state.street) > 0:
            return None                                   # one bluff per street

        # How often to bluff
        fold_rate = self._fold_rate()
        enough = self.my_raises_answered >= BLUFF_MIN_SAMPLE
        prob = BLUFF_BASE
        if enough:
            if fold_rate > 0.50:
                prob = 0.30
            elif fold_rate < 0.25:
                prob = 0.03
        if state.bounty_hit:
            prob += 0.10
        if random.random() > prob:
            return None

        # Size: half the pot when betting, 40% of the pot on top of a call when raising
        pot_after_call = state.pot + facing
        frac = 0.5 if facing == 0 else 0.4
        raise_to = int(state.opp_bet + frac * pot_after_call)
        raise_to = max(state.min_raise, min(state.max_raise, raise_to))
        risk = raise_to - state.my_bet
        if risk <= 0 or risk > BLUFF_MAX_STACK_FRAC * state.my_stack:
            return None

        # Break-even check: they must fold more often than risk / (pot + risk)
        needed_fold = risk / (state.pot + risk)
        if enough and fold_rate < needed_fold - 0.05:
            return None
        return Raise(raise_to)

    # ------------------------------------------------------------------
    # Helpers and opponent tracking
    # ------------------------------------------------------------------
    @staticmethod
    def _count(state, who, action, street=None):
        return sum(1 for (s, w, a, _) in state.history
                   if w == who and a == action and (street is None or s == street))

    def on_hand_end(self, result):
        try:
            h = result.history
            for i, (street, who, action, amount) in enumerate(h):
                if who == "opp":
                    if action == "raise":
                        self.opp_raises += 1
                    elif action == "call":
                        self.opp_calls += 1
                    elif action == "check":
                        self.opp_checks += 1
                    elif action == "fold":
                        self.opp_folds += 1
                elif who == "me" and action == "raise":
                    # how did they answer our raise?
                    if i + 1 < len(h) and h[i + 1][0] == street and h[i + 1][1] == "opp":
                        self.my_raises_answered += 1
                        if h[i + 1][2] == "fold":
                            self.my_raises_folded += 1
        except Exception:
            pass
