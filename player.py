from engine import Bot, Fold, Check, Call, Raise, estimate_equity, evaluate
import math
import random


# ==========================================
# CONFIGURATION
# ==========================================

EQUITY_ITERATIONS = {
    "preflop": 250,
    "flop": 350,
    "turn": 450,
    "river": 500
}

BETA_ALPHA = 2
BETA_BETA = 2


# ==========================================
# MATHEMATICAL FUNCTIONS
# ==========================================

def calculate_call_ev(equity, pot, cost):
    """
    EV of calling relative to folding.
    """

    if cost <= 0:
        return 0.0

    return equity * pot - (1 - equity) * cost


def calculate_bounty_probability(state):

    if state.bounty_hit:
        return 1.0

    rank = state.my_bounty

    known_cards = state.hole_cards + state.board

    remaining_cards = 52 - len(known_cards)

    rank_cards_remaining = (
        4 - sum(card[0] == rank for card in known_cards)
    )

    future_board_cards = 5 - len(state.board)

    if future_board_cards <= 0 or rank_cards_remaining <= 0:
        return 0.0

    no_hit = (
        math.comb(
            remaining_cards - rank_cards_remaining,
            future_board_cards
        )
        /
        math.comb(
            remaining_cards,
            future_board_cards
        )
    )

    return 1.0 - no_hit


def estimate_bounty_win_probability(state, iters=300):
    """
    Estimate P(we win AND bounty triggers).
    """

    bounty_rank = state.my_bounty

    ranks = "23456789TJQKA"
    suits = "shdc"

    deck = [
        rank + suit
        for rank in ranks
        for suit in suits
    ]

    known = set(state.hole_cards + state.board)

    remaining = [
        card for card in deck
        if card not in known
    ]

    cards_needed = 5 - len(state.board)

    bounty_wins = 0

    for _ in range(iters):

        drawn = random.sample(
            remaining,
            2 + cards_needed
        )

        opponent_cards = drawn[:2]

        future_board = drawn[2:]

        complete_board = state.board + future_board

        bounty_triggered = (
            state.bounty_hit
            or any(
                card[0] == bounty_rank
                for card in complete_board
            )
        )

        my_score = evaluate(
            state.hole_cards + complete_board
        )

        opponent_score = evaluate(
            opponent_cards + complete_board
        )

        if bounty_triggered and my_score > opponent_score:
            bounty_wins += 1

    return bounty_wins / iters if iters > 0 else 0.0


def reconstruct_contributions(state):
    """
    Reconstruct contributions from public history.
    """

    contributions = {
        "me": 2 if state.is_button else 4,
        "opp": 4 if state.is_button else 2
    }

    street_bets = {
        "me": 2 if state.is_button else 4,
        "opp": 4 if state.is_button else 2
    }

    current_street = "preflop"

    for street, who, action, amount in state.history:

        if street != current_street:

            current_street = street

            street_bets = {
                "me": 0,
                "opp": 0
            }

        if action in ("call", "raise"):

            previous = street_bets[who]

            increment = max(0, amount - previous)

            contributions[who] += increment

            street_bets[who] = amount

    return contributions


# ==========================================
# PLAYER
# ==========================================

class Player(Bot):

    # ======================================
    # INITIALIZATION
    # ======================================

    def on_match_start(self, info):

        self.opp_folds = 0
        self.opp_calls = 0
        self.opp_raises = 0
        self.opp_checks = 0
        self.opp_decisions = 0

        # Opponent response statistics
        self.opp_bet_opportunities = 0
        self.opp_folds_to_bet = 0
        self.opp_calls_facing_bet = 0
        self.opp_raises_facing_bet = 0

        # Re-raise statistics
        self.opp_raises_facing_our_raise = 0
        self.opp_our_raise_opportunities = 0
        self.opp_reraise_amounts = []

        self.was_button = False

        self.total_hands = 0
        self.total_profit = 0
        self.last_equity = 0.0

    def on_hand_start(self, state):

        self.last_equity = 0.0
        self.was_button = state.is_button

    # ======================================
    # OPPONENT MODELLING
    # ======================================

    def get_opponent_fold_rate(self):

        alpha = BETA_ALPHA + self.opp_folds_to_bet

        beta = (
            BETA_BETA
            + self.opp_bet_opportunities
            - self.opp_folds_to_bet
        )

        return alpha / (alpha + beta)

    def get_opponent_raise_rate(self):

        alpha = BETA_ALPHA + self.opp_raises

        beta = (
            BETA_BETA
            + self.opp_decisions
            - self.opp_raises
        )

        return alpha / (alpha + beta)

    def get_opponent_response_rates(self):
        """
        Response probabilities when facing a bet.
        Uses a Dirichlet prior.
        """

        folds = self.opp_folds_to_bet
        calls = self.opp_calls_facing_bet
        raises = self.opp_raises_facing_bet

        total = folds + calls + raises

        denominator = total + 6

        return {
            "fold": (folds + 2) / denominator,
            "call": (calls + 2) / denominator,
            "raise": (raises + 2) / denominator
        }

    def get_opponent_aggression_frequency(self):
        """
        Aggression frequency = Raises / (Raises + Calls).
        """

        raises = self.opp_raises
        calls = self.opp_calls

        return (
            raises + 2
        ) / (
            raises + calls + 4
        )

    def get_opponent_reraise_rate(self):
        """
        Probability of re-raising our raises.
        """

        raises = self.opp_raises_facing_our_raise

        opportunities = self.opp_our_raise_opportunities

        alpha = raises + 2
        beta = opportunities - raises + 2

        return alpha / (alpha + beta)

    def get_opponent_average_reraise(self):

        if not self.opp_reraise_amounts:
            return 0.0

        return (
            sum(self.opp_reraise_amounts)
            / len(self.opp_reraise_amounts)
        )

    # ======================================
    # EQUITY
    # ======================================

    def get_equity(self, state):

        iterations = EQUITY_ITERATIONS.get(
            state.street,
            300
        )

        equity = estimate_equity(
            state.hole_cards,
            state.board,
            iters=iterations
        )

        self.last_equity = equity

        return equity

    # ======================================
    # BOUNTY EV
    # ======================================

    def calculate_bounty_ev(self, state, equity):

        joint_probability = estimate_bounty_win_probability(
            state,
            iters=200
        )

        contributions = reconstruct_contributions(state)

        matched_opponent_contribution = min(
            contributions["opp"],
            contributions["me"] + state.cost_to_call
        )

        # Only extra bounty reward.
        # Normal pot value is calculated separately.

        extra_bounty_reward = (
            0.5 * matched_opponent_contribution + 10
        )

        return joint_probability * extra_bounty_reward

    # ======================================
    # BET SIZING
    # ======================================

    def choose_bet_size(self, state):

        desired = int(
            state.my_bet + max(4, state.pot * 0.5)
        )

        desired = max(
            state.min_raise,
            desired
        )

        desired = min(
            desired,
            state.max_raise
        )

        return int(desired)

    # ======================================
    # RE-RAISE DETECTION
    # ======================================

    def facing_reraise(self, state):

        history = state.history

        if len(history) < 2:
            return False

        last = history[-1]

        street, who, action, amount = last

        if who != "opp" or action != "raise":
            return False

        # Find the immediately preceding action
        # on the same street.

        for previous in reversed(history[:-1]):

            prev_street, prev_who, prev_action, prev_amount = previous

            if prev_street != street:
                break

            if prev_who == "opp":
                return False

            if prev_who == "me":
                return prev_action == "raise"

        return False

    # ======================================
    # RAISE EV
    # ======================================

    def calculate_raise_ev(
        self,
        state,
        equity,
        raise_amount,
        bounty_ev=0.0
    ):
        """
        Three possible opponent responses:

        1. Fold
        2. Call
        3. Re-raise
        """

        bet_cost = raise_amount - state.my_bet

        if bet_cost <= 0:
            return float("-inf")

        # Opponent probabilities
        fold_probability = self.get_opponent_fold_rate()

        reraise_probability = self.get_opponent_reraise_rate()

        # Remaining probability belongs to calling.
        call_probability = max(
            0.0,
            1.0 - fold_probability - reraise_probability
        )

        # Normalize probabilities.
        total_probability = (
            fold_probability
            + call_probability
            + reraise_probability
        )

        fold_probability /= total_probability
        call_probability /= total_probability
        reraise_probability /= total_probability

        # ----------------------------------
        # Outcome 1: Opponent folds
        # ----------------------------------

        fold_ev = state.pot

        if state.bounty_hit:

            contributions = reconstruct_contributions(state)

            fold_ev += (
                0.5 * contributions["opp"] + 10
            )

        # ----------------------------------
        # Outcome 2: Opponent calls
        # ----------------------------------

        opponent_call = max(
            0,
            raise_amount - state.opp_bet
        )

        called_ev = (
            equity * (
                state.pot + bet_cost + opponent_call
            )
            - bet_cost
            + bounty_ev
        )

        # ----------------------------------
        # Outcome 3: Opponent re-raises
        # ----------------------------------

        average_reraise = self.get_opponent_average_reraise()

        if average_reraise > 0:

            # Estimate opponent's total street contribution.
            estimated_opp_total = (
                state.opp_bet + average_reraise
            )

            call_cost = max(
                0,
                estimated_opp_total - raise_amount
            )

            opponent_increment = max(
                0,
                estimated_opp_total - state.opp_bet
            )

            final_pot = (
                state.pot
                + bet_cost
                + opponent_increment
                + call_cost
            )

            call_ev = (
                equity * final_pot
                - (bet_cost + call_cost)
                + bounty_ev
            )

            # If we fold after the re-raise,
            # our original raise is lost.
            fold_after_reraise_ev = -bet_cost

            reraise_ev = max(
                call_ev,
                fold_after_reraise_ev
            )

        else:

            # Without historical size information,
            # conservatively assume we fold.
            reraise_ev = -bet_cost

        # ----------------------------------
        # Combined expected value
        # ----------------------------------

        total_ev = (
            fold_probability * fold_ev
            +
            call_probability * called_ev
            +
            reraise_probability * reraise_ev
        )

        return total_ev

    # ======================================
    # DECISION AFTER RE-RAISE
    # ======================================

    def decide_call_after_reraise(
        self,
        state,
        equity,
        bounty_ev
    ):

        call_cost = state.cost_to_call

        if call_cost <= 0:
            return Call()

        call_ev = calculate_call_ev(
            equity,
            state.pot,
            call_cost
        )

        call_ev += bounty_ev

        if call_ev > 0:
            return Call()

        return Fold()

    # ======================================
    # MAIN DECISION FUNCTION
    # ======================================

    def get_action(self, state):

        legal = state.legal_actions

        # 1. Calculate equity
        equity = self.get_equity(state)

        # 2. Calculate bounty EV
        bounty_ev = self.calculate_bounty_ev(
            state,
            equity
        )

        # ----------------------------------
        # 3. Facing a bet
        # ----------------------------------

        if state.cost_to_call > 0:

            # Special handling when opponent re-raises us.
            if self.facing_reraise(state):

                if Call in legal:

                    return self.decide_call_after_reraise(
                        state,
                        equity,
                        bounty_ev
                    )

                if Fold in legal:
                    return Fold()

            # Normal call EV
            call_ev = calculate_call_ev(
                equity,
                state.pot,
                state.cost_to_call
            )

            call_ev += bounty_ev

            # Consider raising
            if Raise in legal:

                raise_amount = self.choose_bet_size(state)

                raise_ev = self.calculate_raise_ev(
                    state,
                    equity,
                    raise_amount,
                    bounty_ev
                )

                if raise_ev > call_ev and raise_ev > 0:

                    return Raise(raise_amount)

            # Call when profitable
            if Call in legal and call_ev > 0:

                return Call()

            if Fold in legal:
                return Fold()

        # ----------------------------------
        # 4. Nobody has bet yet
        # ----------------------------------

        else:

            if Raise in legal:

                raise_amount = self.choose_bet_size(state)

                raise_ev = self.calculate_raise_ev(
                    state,
                    equity,
                    raise_amount,
                    bounty_ev
                )

                if raise_ev > 0:

                    return Raise(raise_amount)

            if Check in legal:
                return Check()

        # ----------------------------------
        # 5. Safety fallback
        # ----------------------------------

        if Check in legal:
            return Check()

        if Fold in legal:
            return Fold()

        if Call in legal:
            return Call()

        return Fold()

    # ======================================
    # LEARNING FROM MATCH HISTORY
    # ======================================

    def on_hand_end(self, result):

        self.total_hands += 1
        self.total_profit += result.my_delta

        street_bets = {
            "me": 2 if self.was_button else 4,
            "opp": 4 if self.was_button else 2
        }

        current_street = "preflop"

        our_raise_pending = False

        for street, who, action, amount in result.history:

            if street != current_street:

                current_street = street

                street_bets = {
                    "me": 0,
                    "opp": 0
                }

                our_raise_pending = False

            # ----------------------------------
            # Opponent action
            # ----------------------------------

            if who == "opp":

                # Did opponent respond to our raise?
                if our_raise_pending and action in (
                    "fold",
                    "call",
                    "raise"
                ):

                    self.opp_our_raise_opportunities += 1

                    if action == "raise":

                        self.opp_raises_facing_our_raise += 1

                        previous_opp_bet = street_bets["opp"]

                        reraise_increment = max(
                            0,
                            amount - previous_opp_bet
                        )

                        self.opp_reraise_amounts.append(
                            reraise_increment
                        )

                    our_raise_pending = False

                self.opp_decisions += 1

                # Was opponent facing our bet?
                facing_bet = (
                    street_bets["me"] > street_bets["opp"]
                )

                if facing_bet and action in (
                    "fold",
                    "call",
                    "raise"
                ):

                    self.opp_bet_opportunities += 1

                    if action == "fold":
                        self.opp_folds_to_bet += 1

                    elif action == "call":
                        self.opp_calls_facing_bet += 1

                    elif action == "raise":
                        self.opp_raises_facing_bet += 1

                # General opponent statistics
                if action == "fold":

                    self.opp_folds += 1

                elif action == "call":

                    self.opp_calls += 1
                    street_bets[who] = amount

                elif action == "raise":

                    self.opp_raises += 1
                    street_bets[who] = amount

                elif action == "check":

                    self.opp_checks += 1

            # ----------------------------------
            # Our action
            # ----------------------------------

            else:

                if action == "raise":

                    our_raise_pending = True

                if action in ("call", "raise"):

                    street_bets[who] = amount