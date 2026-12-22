"""
YOUR BOT. This is the only file you edit and submit.

Run it:   python engine.py
Rules, the full list of `state` and `result` fields, and tips are in the problem statement.

To make a trial bot to test against: copy this file (e.g. trial_bot_1.py),
change the logic inside the methods, then run
    python engine.py --opponent trial_bot_1.py
"""

from engine import Bot, Fold, Check, Call, Raise, estimate_equity
preFlop_equity_table={'22': 0.4949, '32s': 0.3586, '32o': 0.3272, '42s': 0.371, '42o': 0.3266, '52s': 0.38, '52o': 0.3437, 
               '62s': 0.374, '62o': 0.3418, '72s': 0.376, '72o': 0.3452, '82s': 0.4061, '82o': 0.3667, '92s': 0.4212,
               '92o': 0.389, 'T2s': 0.4443, 'T2o': 0.4158, 'J2s': 0.4719, 'J2o': 0.4386, 'Q2s': 0.4964, 'Q2o': 0.4633,
               'K2s': 0.5266, 'K2o': 0.5145, 'A2s': 0.5755, 'A2o': 0.5457, '33': 0.5289, '43s': 0.3783, '43o': 0.3467,
               '53s': 0.4031, '53o': 0.3505, '63s': 0.3973, '63o': 0.3582, '73s': 0.4109, '73o': 0.358, '83s': 0.4173,
               '83o': 0.3761, '93s': 0.4289, '93o': 0.4017, 'T3s': 0.456, 'T3o': 0.4176, 'J3s': 0.4849, 'J3o': 0.4396,
               'Q3s': 0.4978, 'Q3o': 0.4818, 'K3s': 0.5388, 'K3o': 0.5085, 'A3s': 0.584, 'A3o': 0.5612, '44': 0.5717,
               '54s': 0.4136, '54o': 0.389, '64s': 0.4139, '64o': 0.3879, '74s': 0.4346, '74o': 0.3786, '84s': 0.419,
               '84o': 0.4019, '94s': 0.4333, '94o': 0.412, 'T4s': 0.4617, 'T4o': 0.4342, 'J4s': 0.495, 'J4o': 0.4659,
               'Q4s': 0.5152, 'Q4o': 0.4925, 'K4s': 0.5541, 'K4o': 0.5305, 'A4s': 0.5812, 'A4o': 0.5722, '55': 0.5906,
               '65s': 0.4439, '65o': 0.4019, '75s': 0.4297, '75o': 0.3992, '85s': 0.4457, '85o': 0.407, '95s': 0.4591,
               '95o': 0.4176, 'T5s': 0.4618, 'T5o': 0.4372, 'J5s': 0.4906, 'J5o': 0.478, 'Q5s': 0.5214, 'Q5o': 0.4997,
               'K5s': 0.5617, 'K5o': 0.5396, 'A5s': 0.5985, 'A5o': 0.5787, '66': 0.6306, '76s': 0.4588, '76o': 0.4134,
               '86s': 0.462, '86o': 0.43, '96s': 0.4702, '96o': 0.4489, 'T6s': 0.4953, 'T6o': 0.457, 'J6s': 0.5079,
               'J6o': 0.4805, 'Q6s': 0.5241, 'Q6o': 0.5121, 'K6s': 0.5644, 'K6o': 0.5367, 'A6s': 0.6014, 'A6o': 0.5832,
               '77': 0.6665, '87s': 0.4671, '87o': 0.4574, '97s': 0.4899, '97o': 0.4574, 'T7s': 0.5015, 'T7o': 0.4728,
               'J7s': 0.5252, 'J7o': 0.4946, 'Q7s': 0.5509, 'Q7o': 0.5259, 'K7s': 0.577, 'K7o': 0.5712, 'A7s': 0.6192,
               'A7o': 0.592, '88': 0.6871, '98s': 0.5063, '98o': 0.4901, 'T8s': 0.5264, 'T8o': 0.4959, 'J8s': 0.5503,
               'J8o': 0.5178, 'Q8s': 0.5535, 'Q8o': 0.5338, 'K8s': 0.5849, 'K8o': 0.5684, 'A8s': 0.6185, 'A8o': 0.5994,
               '99': 0.7126, 'T9s': 0.542, 'T9o': 0.5137, 'J9s': 0.5595, 'J9o': 0.5259, 'Q9s': 0.5836, 'Q9o': 0.5509,
               'K9s': 0.5804, 'K9o': 0.5811, 'A9s': 0.6303, 'A9o': 0.6078, 'TT': 0.7447, 'JTs': 0.5855, 'JTo': 0.5601,
               'QTs': 0.6034, 'QTo': 0.5643, 'KTs': 0.6101, 'KTo': 0.5907, 'ATs': 0.6418, 'ATo': 0.6292, 'JJ': 0.778,
               'QJs': 0.6055, 'QJo': 0.581, 'KJs': 0.6145, 'KJo': 0.6109, 'AJs': 0.6583, 'AJo': 0.6246, 'QQ': 0.8107,
               'KQs': 0.6264, 'KQo': 0.6102, 'AQs': 0.6531, 'AQo': 0.6603, 'KK': 0.8292, 'AKs': 0.6585, 'AKo': 0.6613, 'AA': 0.8571}


class Player(Bot):
    def __init__(self):
        self.opponent_stats = {}
        for street in ["preflop", "flop", "turn", "river"]:
            self.opponent_stats[street] = {
                "fold": 0,
                "call": 0,
                "raise": 0,
                "check": 0}
        self.fold_to_bet = {
                "opportunities": 0,
                "folds": 0}
        self.cached_key = None
        self.cached_equity = None
    
    def on_match_start(self, info):
        # Called once, before hand 1. Set up anything you want to remember for the match.
        pass

    def on_hand_start(self, state):
        # Called at the start of every hand.
        pass

    def record_opponent_action(self, street, action):
        action = action.lower()
        if street in self.opponent_stats:
            if action in self.opponent_stats[street]:
                self.opponent_stats[street][action] += 1

    def get_opponent_frequencies(self, street):
        stats = self.opponent_stats[street]
        total = sum(stats.values())
    
        if total == 0:
            return {
                "fold": 0,
                "call": 0,
                "raise": 0,
                "check": 0
            }
    
        frequencies = {}
        for action, count in stats.items():
            frequencies[action] = count / total
    
        return frequencies
    
    def get_fold_to_bet(self):
        opportunities = self.fold_to_bet["opportunities"]
    
        if opportunities < 20:
            return None
    
        return (self.fold_to_bet["folds"] / opportunities)
    
    def on_hand_end(self, result):
        previous_who = None
        previous_action = None
        previous_street = None
    
        for street, who, action, amount in result.history:
            if who == "opp":
                self.record_opponent_action(street, action)
    
                if (previous_who == "me" and previous_action == "raise" and previous_street == street):
                    self.fold_to_bet["opportunities"] += 1
                    if action == "fold":
                        self.fold_to_bet["folds"] += 1
            previous_who = who
            previous_action = action
            previous_street = street
        
    def get_raise_threshold(self, street):
        frequencies = self.get_opponent_frequencies(street)
        stats = self.opponent_stats[street]
        total = sum(stats.values())
        raise_frequency = frequencies["raise"]

        if total < 30:
            return 0.75
    
        if raise_frequency > 0.40:
            return 0.80
    
        if raise_frequency < 0.15:
            return 0.70
    
        return 0.75
    
    def get_call_threshold(self, state):
        cost = state.cost_to_call
        pot = state.pot

        if cost == 0:
            return 0
    
        if state.bounty_hit:
            reward = 0.5 * (pot + cost) / 2 + 10
            return cost / (pot + cost + reward)
    
        return cost / (pot + cost)
    
    def get_cached_equity(self, state, iterations):
        key = (
            state.hand_number,
            tuple(state.hole_cards),
            tuple(state.board))
    
        if key == self.cached_key:
            return self.cached_equity
    
        equity = estimate_equity(
            state.hole_cards,
            state.board,
            iters=iterations)
    
        self.cached_key = key
        self.cached_equity = equity
    
        return equity
    
    def adjust_equity(self, state, equity):
        for street, who, action, amount in reversed(state.history):
            if who == "opp":
                if action == "raise":
                    adjustments = {
                        "preflop": 0.95,
                        "flop": 0.90,
                        "turn": 0.85,
                        "river": 0.80}
                    return equity * adjustments[street]
                break
        return equity
    
    def get_action(self, state):
        def classify_hand(hole_cards):
            card1, card2 = hole_cards
            rank_order = "23456789TJQKA"
        
            rank1 = card1[0]
            rank2 = card2[0]
            suit1 = card1[1]
            suit2 = card2[1]
        
            if rank1 == rank2:
                return rank1 + rank2
        
            if rank_order.index(rank1) < rank_order.index(rank2):
                rank1, rank2 = rank2, rank1
        
            if suit1 == suit2:
                return rank1 + rank2 + "s"
        
            return rank1 + rank2 + "o"

        if state.legal_actions == {Check}:
            return Check()
        
        if len(state.board) == 0:
            hand = classify_hand(state.hole_cards)
            equity = preFlop_equity_table[hand]
        else:
            iterations = {
            "flop": 100,
            "turn": 150,
            "river": 200}
            equity = self.get_cached_equity(
                state,
                iterations[state.street])

        equity=self.adjust_equity(state,equity)
        pot = state.pot
        pot_odds=self.get_call_threshold(state)

        fold_rate = self.get_fold_to_bet()

        # Bluff Raise
        if (fold_rate is not None and fold_rate > 0.55 and equity < 0.35 and Raise in state.legal_actions and state.cost_to_call == 0):
            bluff_amount = int(0.50 * state.pot)
        
            bluff_amount = max(state.min_raise,min(bluff_amount, state.max_raise))
            return Raise(bluff_amount)
        
        # Raise
        raise_threshold = self.get_raise_threshold(state.street)
        if equity > raise_threshold and Raise in state.legal_actions:
            if equity > 0.90:
                raise_amount = int(0.75 * pot)
            else:
                raise_amount = int(0.50 * pot)
    
            raise_amount = max(state.min_raise,min(raise_amount,state.max_raise))
            return Raise(raise_amount)
        
        # Check
        if Check in state.legal_actions:
            return Check()
                
        # Call
        if Call in state.legal_actions and equity > pot_odds:
            return Call()
    
        # Fold
        return Fold()

    
