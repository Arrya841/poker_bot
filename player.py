"""
YOUR BOT. This is the only file you edit and submit.

Run it:   python engine.py
Rules, the full list of `state` and `result` fields, and tips are in the problem statement.

To make a trial bot to test against: copy this file (e.g. trial_bot_1.py),
change the logic inside the methods, then run
    python engine.py --opponent trial_bot_1.py
"""

from engine import Bot, Fold, Check, Call, Raise, estimate_equity, evaluate
import math
import random

# CONFIGURATION
EQUITY_ITERATIONS = {
    "preflop": 250,
    "flop": 350,
    "turn": 450,
    "river": 500
}

BETA_ALPHA = 2
BETA_BETA = 2

# MATHEMATICAL FUNCTIONS
def calculate_call_ev(equity, pot, cost):
    """
    EV of calling, relative to folding.

    Winning profit = current pot
    Losing cost = amount required to call
    """

    if cost <= 0:
        return 0.0

    return (
        equity * pot
        - (1 - equity) * cost
    )

def calculate_bounty_probability(state):
    """
    Probability that our own bounty condition
    is triggered by the final board.

    Uses only our cards and the visible board.
    """

    if state.bounty_hit:
        return 1.0

    rank = state.my_bounty

    known_cards = state.hole_cards + state.board

    remaining_cards = 52 - len(known_cards)

    rank_cards_remaining = (
        4 - sum(card[0] == rank for card in known_cards)
    )

    future_board_cards = 5 - len(state.board)

    if future_board_cards <= 0:
        return 0.0

    if rank_cards_remaining <= 0:
        return 0.0

    # Probability that none of the remaining board cards contains our bounty rank.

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
    Estimate P(we win AND our bounty rank appears).

    Uses Monte Carlo simulation.
    """

    bounty_rank = state.my_bounty

    # Build a standard 52-card deck.
    ranks = "23456789TJQKA"
    suits = "shdc"

    deck = [
        rank + suit
        for rank in ranks
        for suit in suits
    ]

    # Remove our known cards and the visible board.
    known = set(state.hole_cards + state.board)

    remaining = [
        card for card in deck
        if card not in known
    ]

    cards_needed = 5 - len(state.board)

    bounty_wins = 0

    for _ in range(iters):

        # Draw opponent's two cards and missing board cards.
        drawn = random.sample(
            remaining,
            2 + cards_needed
        )

        opponent_cards = drawn[:2]

        future_board = drawn[2:]

        complete_board = state.board + future_board

        # Check whether our bounty rank appears.
        bounty_triggered = (
            state.bounty_hit
            or any(card[0] == bounty_rank
                   for card in complete_board)
        )

        # Evaluate both players' final hands.
        my_score = evaluate(
            state.hole_cards + complete_board
        )

        opponent_score = evaluate(
            opponent_cards + complete_board
        )

        # Bounty is awarded only if we win outright.
        if bounty_triggered and my_score > opponent_score:
            bounty_wins += 1

    return bounty_wins / iters if iters > 0 else 0.0

def reconstruct_contributions(state):
    """
    Reconstruct approximate contributions from public history.

    Includes the initial blinds and subsequent street actions.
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

def calculate_bounty_ev(state, iters=300):
    """
    Calculate expected bounty reward.

    Uses joint probability:
    P(Win AND Bounty Triggered)
    """

    bounty_probability = estimate_bounty_win_probability(
        state,
        iters=iters
    )

    # Estimate opponent's total contribution so far.
    contributions = reconstruct_contributions(state)

    opponent_contribution = contributions["opp"]

    # Engine's actual bounty payout formula.
    bounty_payout = int(1.5 * opponent_contribution) + 10

    bounty_ev = bounty_probability * bounty_payout

    return bounty_ev

class Player(Bot):

    def on_match_start(self, info):
        # Called once, before hand 1. Set up anything you want to remember for the match.
        # General opponent statistics
        self.opp_folds = 0
        self.opp_calls = 0
        self.opp_raises = 0
        self.opp_checks = 0
        self.opp_decisions = 0

        # Statistics when opponent faces a bet
        self.opp_bet_opportunities = 0
        self.opp_folds_to_bet = 0
        self.opp_calls_facing_bet = 0
        self.opp_raises_facing_bet = 0

        self.was_button = False

        # Performance statistics
        self.total_hands = 0
        self.total_profit = 0
        self.last_equity = 0.0

        # Track opponent re-raises specifically against our raises.
        self.opp_raises_facing_our_raise = 0
        self.opp_our_raise_opportunities = 0

    def on_hand_start(self, state):
        self.last_equity = 0.0
        self.was_button = state.is_button

    # OPPONENT MODELLING
    
    def get_opponent_fold_rate(self):
        """
        Bayesian estimate of opponent folding
        when facing a bet.
        """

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
        Estimate opponent's response probabilities
        when facing a bet.

        Uses a Dirichlet prior with alpha = 2
        for fold, call and raise.
        """

        folds = self.opp_folds_to_bet
        calls = self.opp_calls_facing_bet
        raises = self.opp_raises_facing_bet

        total = folds + calls + raises

        denominator = total + 6

        fold_rate = (folds + 2) / denominator
        call_rate = (calls + 2) / denominator
        raise_rate = (raises + 2) / denominator

        return {
            "fold": fold_rate,
            "call": call_rate,
            "raise": raise_rate
        }

    # EQUITY ESTIMATION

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

    # BOUNTY EV

    def calculate_bounty_ev(self, state, equity):
        """
        Expected EXTRA bounty reward.

        Uses the joint Monte Carlo probability:
        P(we win outright AND our bounty rank appears).

        The normal pot is already included in call/raise EV,
        so only the extra bounty reward is added here.
        """

        joint_probability = estimate_bounty_win_probability(
            state,
            iters=200
        )

        contributions = reconstruct_contributions(state)

        # Estimate the opponent contribution matched by our call.
        matched_opponent_contribution = min(
            contributions["opp"],
            contributions["me"] + state.cost_to_call
        )

        # Engine payout = 1.5*C + 10.
        # The ordinary pot already accounts for C,
        # so add only the extra 0.5*C + 10.
        extra_bounty_reward = (
            0.5 * matched_opponent_contribution + 10
        )

        return joint_probability * extra_bounty_reward

    # BET SIZING

    def choose_bet_size(self, state):

        # Target approximately half the pot.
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

    # RAISE EV

    def calculate_raise_ev(
        self,
        state,
        equity,
        raise_amount,
        bounty_ev=0.0
    ):
        """
        Simplified raise EV.

        Assumes opponent either folds or calls.
        Re-raises are not modelled yet.
        """

        fold_probability = self.get_opponent_fold_rate()

        bet_cost = raise_amount - state.my_bet

        opponent_call = max(
            0,
            raise_amount - state.opp_bet
        )

        if bet_cost <= 0:
            return float("-inf")

        # If opponent folds, we win the existing pot.
        fold_ev = state.pot

        # If opponent calls:
        called_ev = (
            equity * (state.pot + opponent_call)
            - (1 - equity) * bet_cost
        )

        # If the bounty condition is already visible, we also
        # receive its EXTRA reward when the opponent folds.
        # Do not add the full payout: the pot already contains
        # the opponent's contribution.
        if state.bounty_hit:
            contributions = reconstruct_contributions(state)
            fold_extra_bounty = (
                0.5 * contributions["opp"] + 10
            )
            fold_ev += fold_extra_bounty

        # If called, use the joint Monte Carlo bounty EV.
        # This is an approximation using the call-sized
        # contribution estimate calculated for this decision.
        called_ev += bounty_ev

        return (
            fold_probability * fold_ev
            +
            (1 - fold_probability) * called_ev
        )
    def get_opponent_reraise_rate(self):
        """
        Estimate how often the opponent re-raises
        when facing one of our raises.

        Uses Beta(2, 2) smoothing.
        """

        raises = self.opp_raises_facing_our_raise
        opportunities = self.opp_our_raise_opportunities

        alpha = raises + 2
        beta = opportunities - raises + 2

        return alpha / (alpha + beta)       

    def get_action(self, state):
        # Called every time it is your turn. Must return Fold(), Check(), Call() or Raise(amount).
        legal = state.legal_actions

        # 1. Estimate equity
        equity = self.get_equity(state)

        # 2. Estimate bounty value
        bounty_ev = self.calculate_bounty_ev(
            state,
            equity
        )

        # 3. Opponent behaviour is used inside calculate_raise_ev.

        # 4. Facing a bet
        if state.cost_to_call > 0:

            call_ev = calculate_call_ev(
                equity,
                state.pot,
                state.cost_to_call
            )

            # Add estimated bounty value.
            call_ev += bounty_ev

            # Check whether raising is legal.
            if Raise in legal:

                raise_amount = self.choose_bet_size(
                    state
                )

                raise_ev = self.calculate_raise_ev(
                    state,
                    equity,
                    raise_amount,
                    bounty_ev
                )

                if raise_ev > call_ev and raise_ev > 0:

                    return Raise(raise_amount)

            # Call when its estimated EV is positive.
            if Call in legal and call_ev > 0:

                return Call()

            if Fold in legal:
                return Fold()

        # 5. Nobody has bet yet.
        else:

            if Raise in legal:

                raise_amount = self.choose_bet_size(
                    state
                )

                raise_ev = self.calculate_raise_ev(
                    state,
                    equity,
                    raise_amount,
                    bounty_ev
                )

                # Raise only when the estimated EV is positive.
                if raise_ev > 0:

                    return Raise(raise_amount)

            if Check in legal:
                return Check()

        # 6. Safety fallback
        if Check in legal:
            return Check()

        if Fold in legal:
            return Fold()

        if Call in legal:
            return Call()

        return Fold()


    def on_hand_end(self, result):

        self.total_hands += 1
        self.total_profit += result.my_delta

        # Initial blind contributions
        street_bets = {
            "me": 2 if self.was_button else 4,
            "opp": 4 if self.was_button else 2
        }

        current_street = "preflop"
        our_raise_pending = False

        for street, who, action, amount in result.history:

            # Reset street bets when a new street begins
            if street != current_street:
                current_street = street
                street_bets = {
                    "me": 0,
                    "opp": 0
                }

            if who == "opp":
                # Did the opponent respond to one of our raises?
                if our_raise_pending and action in ("fold", "call", "raise"):
                    self.opp_our_raise_opportunities += 1
                    if action == "raise":
                        self.opp_raises_facing_our_raise += 1

                    our_raise_pending = False

                self.opp_decisions += 1

                # Was opponent facing our bet?
                facing_bet = (
                    street_bets["me"] > street_bets["opp"]
                )

                if facing_bet and action in ("fold", "call", "raise"):

                    self.opp_bet_opportunities += 1

                    if action == "fold":
                        self.opp_folds_to_bet += 1

                    elif action == "call":
                        self.opp_calls_facing_bet += 1

                    elif action == "raise":
                        self.opp_raises_facing_bet += 1

                # General statistics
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

            else:
                if action == "raise":
                    our_raise_pending = True
                # Update our street contribution
                if action in ("call", "raise"):
                    street_bets[who] = amount
