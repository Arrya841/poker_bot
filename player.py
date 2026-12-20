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

class Player(Bot):

    def on_match_start(self, info):
        # Called once, before hand 1. Set up anything you want to remember for the match.
        # Opponent statistics
        self.opp_folds = 0
        self.opp_calls = 0
        self.opp_raises = 0
        self.opp_checks = 0

        self.opp_decisions = 0

        # Performance statistics
        self.total_hands = 0
        self.total_profit = 0

        self.last_equity = 0.0

    def on_hand_start(self, state):
        # Called at the start of every hand.
        self.last_equity = 0.0

    # OPPONENT MODELLING
    
    def get_opponent_fold_rate(self):
        """
        Bayesian smoothing using a Beta(2,2) prior.

        Prevents extreme estimates from small samples.
        """

        alpha = BETA_ALPHA + self.opp_folds

        beta = (
            BETA_BETA
            + self.opp_decisions
            - self.opp_folds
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

        bounty_probability = calculate_bounty_probability(
            state
        )

        contributions = reconstruct_contributions(state)

        # Estimate opponent's currently matched contribution.
        matched_opponent_contribution = min(
            contributions["opp"],
            contributions["me"] + state.cost_to_call
        )

        bounty_amount = (
            int(1.5 * matched_opponent_contribution) + 10
        )

        # Approximate probability of winning AND triggering bounty.
        joint_probability = equity * bounty_probability
        return joint_probability * bounty_amount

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
        raise_amount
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

        # Bounty on an already-triggered condition
        # can also be won if the opponent folds.
        if state.bounty_hit:

            contributions = reconstruct_contributions(state)

            bounty_amount = (
                int(1.5 * contributions["opp"]) + 10
            )

            fold_ev += bounty_amount

            # Approximate bounty value if the bet is called.
            called_ev += equity * bounty_amount

        return (
            fold_probability * fold_ev
            +
            (1 - fold_probability) * called_ev
        )        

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

        # 3. Estimate opponent behaviour
        fold_rate = self.get_opponent_fold_rate()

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
                    raise_amount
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
                    raise_amount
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
        # Called after every hand with the result.
        self.total_hands += 1

        self.total_profit += result.my_delta

        for street, who, action, amount in result.history:

            if who != "opp":
                continue

            self.opp_decisions += 1

            if action == "fold":
                self.opp_folds += 1

            elif action == "call":
                self.opp_calls += 1

            elif action == "raise":
                self.opp_raises += 1

            elif action == "check":
                self.opp_checks += 1
