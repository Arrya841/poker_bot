"""
Head-to-Head PokerBots Tournament

Bot A: player.py
Bot B: trial_bot.py

Runs both bots against each other with:
- Multiple seeds
- Seat swapping
- Combined bankroll comparison
- Hands won and bounty wins
- Illegal action tracking
"""

import os

import engine


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BOT_A = "player.py"
BOT_B = "trial_bot.py"
BOT_A_NAME = os.path.splitext(os.path.basename(BOT_A))[0]
BOT_B_NAME = os.path.splitext(os.path.basename(BOT_B))[0]

HANDS_PER_MATCH = 1000

SEEDS = [21, 42, 100, 2026, 9999]


# --------------------------------------------------
# STATISTICS
# --------------------------------------------------

stats = {
    BOT_A_NAME: {
        "bankroll": 0,
        "hands_won": 0,
        "bounty_wins": 0,
        "illegal": 0,
        "time_used": 0
    },
    BOT_B_NAME: {
        "bankroll": 0,
        "hands_won": 0,
        "bounty_wins": 0,
        "illegal": 0,
        "time_used": 0
    }
}


def record_result(result):
    for bot in result["players"]:
        name = bot["name"]

        stats[name]["bankroll"] += bot["bankroll"]
        stats[name]["hands_won"] += bot["hands_won"]
        stats[name]["bounty_wins"] += bot["bounty_wins"]
        stats[name]["illegal"] += bot["illegal"]
        stats[name]["time_used"] += bot["time_used"]


# --------------------------------------------------
# RUN TOURNAMENT
# --------------------------------------------------

print("\n==========================================")
print("       POKERBOTS HEAD-TO-HEAD")
print("==========================================")

print(f"\nBot A: {BOT_A}")
print(f"Bot B: {BOT_B}")
print(f"Hands per match: {HANDS_PER_MATCH}")
print(f"Seeds: {SEEDS}")

for seed in SEEDS:

    print("\n\n==========================================")
    print(f"                 SEED {seed}")
    print("==========================================")

    # Match 1: Bot A in seat 0, Bot B in seat 1
    print("\nRunning Match 1: A vs B")

    result_1 = engine.play_match(
        BOT_A,
        BOT_B,
        seed=seed,
        num_hands=HANDS_PER_MATCH
    )

    engine._print_match("Match 1: A vs B", result_1)
    record_result(result_1)

    # Match 2: Swap seats, same cards
    print("\nRunning Match 2: B vs A")

    result_2 = engine.play_match(
        BOT_B,
        BOT_A,
        seed=seed,
        num_hands=HANDS_PER_MATCH
    )

    engine._print_match("Match 2: B vs A", result_2)
    record_result(result_2)


# --------------------------------------------------
# FINAL RESULTS
# --------------------------------------------------

print("\n\n==========================================")
print("             FINAL RESULTS")
print("==========================================")

print(f"\n{'Metric':<22}{'Bot A':>15}{'Bot B':>15}")
print("-" * 52)

metrics = [
    ("Bankroll", "bankroll"),
    ("Hands won", "hands_won"),
    ("Bounty wins", "bounty_wins"),
    ("Illegal actions", "illegal"),
    ("Time used (sec)", "time_used")
]

for label, key in metrics:

    a = stats[BOT_A_NAME][key]
    b = stats[BOT_B_NAME][key]

    if key == "time_used":
        print(f"{label:<22}{a:>15.2f}{b:>15.2f}")
    else:
        print(f"{label:<22}{a:>+15}{b:>+15}")


# --------------------------------------------------
# WINNER
# --------------------------------------------------

a_bankroll = stats[BOT_A_NAME]["bankroll"]
b_bankroll = stats[BOT_B_NAME]["bankroll"]

print("\n==========================================")

if a_bankroll > b_bankroll:
    print("WINNER: BOT A (player.py)")
elif b_bankroll > a_bankroll:
    print("WINNER: BOT B (trial_bot.py)")
else:
    print("RESULT: DRAW")

print("==========================================")

print("\nTournament completed.")