"""
YOUR BOT for the FinDECK Quant Track PokerBots Challenge.

================================================================================
HOW THIS BOT THINKS (read this before the interview - you will be asked!)
================================================================================

The whole bot is one idea, applied everywhere:

    call if   equity > cost_to_call / (pot + cost_to_call)        <- pot odds rule

...but with THREE corrections layered on top, because a real opponent is not a
random hand:

1. RANGE ADJUSTMENT (`_effective_equity`)
   `estimate_equity()` from engine.py assumes the opponent holds a totally
   random hand. A real opponent who bets is usually stronger than random. So
   whenever we face a bet, we subtract a small "range discount" from our raw
   Monte-Carlo equity before comparing it to pot odds. The discount is BIGGER
   when the opponent raises rarely (so a raise from them is scary) and SMALLER
   when they raise constantly (so a raise from them is often a bluff).

2. OPPONENT MODELLING (`self.opp_folds/calls/raises/checks`)
   We count every action the opponent takes across the whole match (updated
   in on_hand_end from `result.history`). From these counts we derive:
     - fold frequency  -> how often to bluff them (bluff more vs. folders)
     - aggression freq -> how much to trust their raises (trust more vs. a
                           player who raises rarely; trust less vs. a maniac)

3. BOUNTY AWARENESS (`self._bounty_votes`, `state.bounty_hit`)
   - Our own bounty: `state.bounty_hit` is given directly by the engine, so we
     simply bet bigger and call/raise a bit looser when it is True (winning
     the hand is worth extra chips).
   - Their bounty: we never see the opponent's bounty rank, but whenever a
     hand reaches showdown AND their bounty hit, `on_hand_end` tells us. The
     rank must be one of their hole cards or the board, so we take the set of
     ranks on (their revealed hole cards + the board) and give each one a
     fractional "vote". Over a 25-hand bounty epoch, the rank with the most
     votes is our best guess for their current bounty. When that rank is on
     the board, we assume they might have extra incentive to continue, so we
     bluff less and need a bit more equity to call.

Bet sizing is pot-fraction based (bigger with stronger hands and with our own
bounty hit), always converted through `_raise_to()` so the final amount is
clamped into [state.min_raise, state.max_raise].

SPEED: preflop equity is cached forever per canonical hand (rank-rank-suited),
so the ~169 distinct starting hands are only ever simulated once each with a
big sample (1200 iterations), then reused instantly for the rest of the
match. Postflop equity is cached per (hole, board) for the rest of the
current hand, and the Monte-Carlo sample size shrinks automatically as
`state.time_left` runs low, so the bot can never burn through its 60s time
bank.

SAFETY: every decision is produced by `_decide()` but returned through
`_safe()`, which re-checks it against `state.legal_actions` and clamps any
raise into range. If anything in our own logic throws an exception, we catch
it in `get_action` and fall back to the simplest safe action (check, else
call, else fold) instead of crashing - a crash disables the bot for the rest
of the match, which is the single most costly mistake we could make.
================================================================================
"""

import random

from engine import Bot, Fold, Check, Call, Raise, estimate_equity, evaluate

RANK_ORDER = "23456789TJQKA"


class Player(Bot):

    # ------------------------------------------------------------------
    # Engine entry points
    # ------------------------------------------------------------------

    def on_match_start(self, info):
        self.info = info

        # Opponent action counts, kept for the whole match.
        self.opp_folds = 0
        self.opp_calls = 0
        self.opp_raises = 0
        self.opp_checks = 0

        # Preflop equity never needs to be recomputed: there are only 169
        # distinct starting hands (rank, rank, suited?). Cache forever.
        self._preflop_cache = {}

        # Bounty-rank votes for the CURRENT 25-hand epoch, reset whenever the
        # epoch changes (see on_hand_start).
        self._bounty_votes = {}
        self._current_epoch = None

        # Per-hand equity cache (board doesn't change between our own
        # decisions within one street, so repeated calls are instant).
        self._hand_cache = {}

    def on_hand_start(self, state):
        self._hand_cache = {}
        epoch = (state.hand_number - 1) // self.info.bounty_every
        if epoch != self._current_epoch:
            self._current_epoch = epoch
            self._bounty_votes = {}

    def get_action(self, state):
        try:
            action = self._decide(state)
        except Exception:
            action = None
        return self._safe(action, state)

    def on_hand_end(self, result):
        for _street, who, action, _amount in result.history:
            if who != "opp":
                continue
            if action == "fold":
                self.opp_folds += 1
            elif action == "call":
                self.opp_calls += 1
            elif action == "raise":
                self.opp_raises += 1
            elif action == "check":
                self.opp_checks += 1

        # Learn about the opponent's bounty rank whenever we got a free look
        # at their cards and their bounty paid out.
        if result.opp_bounty_hit and result.opp_hole_cards:
            candidates = {c[0] for c in result.opp_hole_cards} | {c[0] for c in result.board}
            if candidates:
                weight = 1.0 / len(candidates)
                for rank in candidates:
                    self._bounty_votes[rank] = self._bounty_votes.get(rank, 0.0) + weight

    # ------------------------------------------------------------------
    # Core decision logic
    # ------------------------------------------------------------------

    def _decide(self, state):
        iters = self._iters_budget(state)
        equity = self._get_equity(state, iters)
        eff_equity = self._effective_equity(equity, state)

        if state.cost_to_call == 0:
            return self._act_unopposed(state, eff_equity)
        return self._act_facing_bet(state, eff_equity)

    def _act_unopposed(self, state, eff_equity):
        """Nobody has bet this street yet: decide between betting, checking
        or a pure bluff bet."""
        can_raise = Raise in state.legal_actions

        value_threshold = 0.56
        if state.is_button:
            value_threshold -= 0.04          # button can open wider
        if state.bounty_hit:
            value_threshold -= 0.05          # our bounty hand: play it more

        # Barrel cap: if the opponent has already called/raised on an
        # earlier street THIS hand (so they likely aren't on pure air), and
        # all we hold is a bare one-pair-or-worse made hand, require extra
        # equity before firing yet another bet. This is what stops the
        # "bet-bet-bet with weak top pair" leak into a continuing opponent.
        cont = self._opp_continuation_score(state)
        category = self._hand_category(state)
        if category is not None and category <= 1 and cont > 0:
            value_threshold += 0.05 * min(cont, 2)

        value_threshold = max(0.45, value_threshold)

        if can_raise and eff_equity > value_threshold:
            # Occasionally slow-play a very strong hand instead of betting,
            # so we are not predictable ("always bets the nuts").
            if eff_equity > 0.82 and Check in state.legal_actions and random.random() < 0.15:
                return Check()
            frac = self._value_fraction(eff_equity, state)
            return Raise(self._raise_to(state, frac))

        if can_raise and random.random() < self._bluff_probability(state):
            frac = random.choice((0.5, 0.65))
            return Raise(self._raise_to(state, frac))

        if Check in state.legal_actions:
            return Check()
        if Call in state.legal_actions:
            return Call()
        return Fold()

    def _act_facing_bet(self, state, eff_equity):
        """Opponent has bet more than us: decide between raising, calling,
        a bluff-raise, or folding."""
        can_raise = Raise in state.legal_actions
        pot_odds = state.cost_to_call / (state.pot + state.cost_to_call)

        strong_threshold = 0.68
        if state.bounty_hit:
            strong_threshold -= 0.05

        cont = self._opp_continuation_score(state)
        category = self._hand_category(state)
        if category is not None and category <= 1 and cont > 0:
            strong_threshold += 0.05 * min(cont, 2)

        # Danger re-raise: the opponent raised US on a board that is already
        # paired (or worse). That public card gives them an easy way to hold
        # trips/a boat, something raw equity-vs-random can't see since it
        # only looks at OUR hand against a uniformly random one. Two pair or
        # worse needs to be a lot more scared of re-raising back here.
        danger = self._board_pair_danger(state)
        if danger > 0 and category is not None and category <= 2 and self._opp_reraised_this_street(state):
            strong_threshold += 0.08 * danger

        # Value raise, but not every single time (mix in flat calls so our
        # raising frequency isn't a pure "I only raise the nuts" tell).
        if can_raise and eff_equity > strong_threshold and random.random() > 0.20:
            frac = self._value_fraction(eff_equity, state)
            return Raise(self._raise_to(state, frac))

        # Semi-bluff raise: a hand with real but not-yet-great equity, mixed
        # in some of the time to keep opponents honest and build bigger pots
        # when our draw gets there.
        if can_raise and 0.35 < eff_equity <= strong_threshold:
            if random.random() < self._bluff_probability(state) * 0.6:
                return Raise(self._raise_to(state, random.choice((0.5, 0.65))))

        margin = self._call_margin(state)
        if eff_equity > pot_odds + margin:
            return Call()

        # Pure bluff-raise with a weak hand: only cheap relative to our stack,
        # and only worth trying against an opponent who folds a fair amount.
        if can_raise and state.my_stack > state.cost_to_call * 3:
            if random.random() < self._bluff_probability(state) * 0.5:
                return Raise(self._raise_to(state, 0.6))

        if Check in state.legal_actions:
            return Check()
        return Fold()

    # ------------------------------------------------------------------
    # Equity estimation + caching
    # ------------------------------------------------------------------

    def _canonical_preflop_key(self, hole_cards):
        r1, r2 = hole_cards[0][0], hole_cards[1][0]
        suited = hole_cards[0][1] == hole_cards[1][1]
        if RANK_ORDER.index(r1) < RANK_ORDER.index(r2):
            r1, r2 = r2, r1
        return (r1, r2, suited)

    def _get_equity(self, state, iters):
        if not state.board:
            key = self._canonical_preflop_key(state.hole_cards)
            cached = self._preflop_cache.get(key)
            if cached is not None:
                return cached
            equity = estimate_equity(state.hole_cards, [], iters=1200)
            self._preflop_cache[key] = equity
            return equity

        cache_key = (tuple(sorted(state.hole_cards)), tuple(sorted(state.board)))
        cached = self._hand_cache.get(cache_key)
        if cached is not None:
            return cached
        equity = estimate_equity(state.hole_cards, state.board, iters=iters)
        self._hand_cache[cache_key] = equity
        return equity

    def _iters_budget(self, state):
        """Shrink the Monte-Carlo sample size as the time bank runs low, so
        we can never time out mid-match."""
        t = state.time_left
        if t <= 2:
            return 30
        if t <= 8:
            return 60
        if t <= 20:
            return 150
        if t <= 40:
            return 250
        return 350

    # ------------------------------------------------------------------
    # Opponent modelling
    # ------------------------------------------------------------------

    def _opp_fold_freq(self):
        # Bayesian smoothing (a Beta(2,2)-ish prior worth 4 pseudo-observations
        # at 0.5) instead of a hard "not enough data" cutoff: this reacts to
        # the very first few hands while still being cautious until the
        # sample is large, with no discontinuity at any fixed sample size.
        continued = self.opp_calls + self.opp_raises
        total = continued + self.opp_folds
        prior = 4.0
        return (self.opp_folds + prior * 0.5) / (total + prior)

    def _opp_aggression_freq(self):
        total = self.opp_calls + self.opp_raises
        prior = 4.0
        return (self.opp_raises + prior * 0.5) / (total + prior)

    def _opp_continuation_score(self, state):
        """How much this opponent has already shown willingness to keep
        putting chips in on EARLIER streets of the CURRENT hand (voluntary
        calls/raises). A caller or re-raiser from a previous street is far
        more likely to hold a real hand than estimate_equity's "random hand"
        assumption, regardless of our match-wide read on them. Capped so one
        wild hand can't swing decisions too far."""
        score = 0.0
        for street, who, action, _amount in state.history:
            if street == state.street or who != "opp":
                continue
            if action == "call":
                score += 1.0
            elif action == "raise":
                score += 1.6
        return min(4.0, score)

    def _hand_category(self, state):
        """0 = high card, 1 = one pair, ... 8 = straight flush. None preflop
        (evaluate() needs at least 5 cards, so it only works from the flop
        on)."""
        if len(state.board) < 3:
            return None
        return evaluate(state.hole_cards + state.board) >> 20

    def _board_pair_danger(self, state):
        """0 = no public pair, 1 = board has a pair, 2 = board already has
        trips/quads. A paired board is the single most common way a modest
        hand (one/two pair) loses a big pot: the opponent only needs to
        match that one pair to make trips or better, which `estimate_equity`
        can't factor in since it treats their hole cards as uniformly
        random regardless of what they just did."""
        if not state.board:
            return 0
        counts = {}
        for card in state.board:
            counts[card[0]] = counts.get(card[0], 0) + 1
        best = max(counts.values())
        if best >= 3:
            return 2
        if best >= 2:
            return 1
        return 0

    def _opp_reraised_this_street(self, state):
        """True if, on the CURRENT street, the opponent raised after we had
        already acted (a genuine re-raise of our bet, not just their first
        bet into a checked pot)."""
        we_acted = False
        for street, who, action, _amount in state.history:
            if street != state.street:
                continue
            if who == "me":
                we_acted = True
            elif who == "opp" and action == "raise" and we_acted:
                return True
        return False

    def _guessed_opp_bounty(self):
        total = sum(self._bounty_votes.values())
        if total < 1.5 or not self._bounty_votes:
            return None
        rank, value = max(self._bounty_votes.items(), key=lambda kv: kv[1])
        average = total / 13.0
        if value > average * 1.8:
            return rank
        return None

    def _board_hints_opp_bounty(self, state):
        guess = self._guessed_opp_bounty()
        if guess is None:
            return False
        return any(card[0] == guess for card in state.board)

    # ------------------------------------------------------------------
    # Equity / threshold adjustments
    # ------------------------------------------------------------------

    def _effective_equity(self, equity, state):
        """Discount raw Monte-Carlo equity because a real opponent usually
        has a narrower, stronger range than the random hand
        `estimate_equity` assumes. Two independent sources of discount:
        (1) facing a bet right now (scarier the less they usually raise and
        the bigger the bet is relative to the pot), and (2) they already
        voluntarily continued on an earlier street THIS hand, which applies
        even when we're the one about to bet - that's what should stop us
        from barrelling a bare pair into someone who keeps calling us."""
        discount = 0.0
        if state.cost_to_call > 0:
            aggression = self._opp_aggression_freq()
            discount += 0.11 - 0.08 * aggression
            bet_ratio = state.cost_to_call / max(1, state.pot)
            discount += min(0.05, bet_ratio * 0.05)
        cont = self._opp_continuation_score(state)
        discount += min(0.18, cont * 0.045)
        # A re-raise on a board that's already paired is the classic sign of
        # trips-or-better, independent of this opponent's overall stats.
        if state.cost_to_call > 0 and self._opp_reraised_this_street(state):
            discount += 0.035 * self._board_pair_danger(state)
        return max(0.0, equity - discount)

    def _call_margin(self, state):
        """Extra equity required above pure pot odds before calling. A safety
        buffer by default, loosened against a loose/aggressive opponent and
        tightened when the board hints the opponent's bounty may have hit or
        they've already continued earlier this hand."""
        margin = 0.03
        aggression = self._opp_aggression_freq()
        fold_freq = self._opp_fold_freq()
        if aggression > 0.6 and fold_freq < 0.45:
            margin -= 0.05   # loose/aggressive: call wider, they bluff a lot
        elif aggression < 0.3:
            margin += 0.03   # rarely raises: respect it more
        if self._board_hints_opp_bounty(state):
            margin += 0.05
        margin += min(0.06, self._opp_continuation_score(state) * 0.02)
        if self._opp_reraised_this_street(state):
            margin += 0.02 * self._board_pair_danger(state)
        return margin

    def _bluff_probability(self, state):
        fold_freq = self._opp_fold_freq()
        aggression = self._opp_aggression_freq()
        base = 0.08 + max(0.0, fold_freq - 0.5) * 0.5
        if aggression < 0.25 and fold_freq < 0.4:
            base *= 0.4   # calling station: bluffing rarely pays here
        if self._board_hints_opp_bounty(state):
            base *= 0.5   # they may feel protected by a hit bounty
        if state.street in ("turn", "river"):
            base *= 0.75  # late-street bluffs are the most expensive to lose
        committed = state.my_bet + state.cost_to_call
        stack_frac = committed / max(1, state.my_stack + committed)
        if stack_frac > 0.4:
            base *= 0.5   # don't bluff off a big chunk of our stack lightly
        return min(0.35, max(0.02, base))

    # ------------------------------------------------------------------
    # Bet sizing
    # ------------------------------------------------------------------

    def _value_fraction(self, equity, state):
        if equity > 0.85:
            frac = random.choice((0.75, 0.9, 1.1))
        elif equity > 0.70:
            frac = random.choice((0.6, 0.75))
        else:
            frac = random.choice((0.45, 0.55))
        if state.bounty_hit:
            frac += 0.15
        # Exploit tendencies: a calling station (low fold frequency) still
        # pays off a bigger value bet, so size up against them. A tight
        # folder gives those bigger sizes up as free information, so keep
        # value bets smaller against them (bet just enough to get called by
        # worse) and lean on bluff frequency instead.
        fold_freq = self._opp_fold_freq()
        if fold_freq < 0.35:
            frac += 0.15
        elif fold_freq > 0.65:
            frac -= 0.1
        return max(0.3, frac)

    def _raise_to(self, state, frac):
        """Translate a pot-fraction bet size into the TOTAL street bet the
        engine expects from Raise(amount), then clamp into the legal range."""
        pot_after_call = state.pot + state.cost_to_call
        target = state.my_bet + state.cost_to_call + frac * pot_after_call
        target = int(round(target))
        target = max(state.min_raise, min(state.max_raise, target))
        return target

    # ------------------------------------------------------------------
    # Safety net
    # ------------------------------------------------------------------

    def _safe(self, action, state):
        legal = state.legal_actions
        if isinstance(action, Fold) and Fold in legal:
            return action
        if isinstance(action, Check) and Check in legal:
            return action
        if isinstance(action, Call) and Call in legal:
            return action
        if isinstance(action, Raise) and Raise in legal:
            try:
                amount = int(action.amount)
            except (TypeError, ValueError):
                amount = state.min_raise
            amount = max(state.min_raise, min(state.max_raise, amount))
            return Raise(amount)

        # Fallback if our logic produced something illegal (or crashed):
        # the safest possible action, in order of preference.
        if Check in legal:
            return Check()
        if Call in legal:
            return Call()
        return Fold()
