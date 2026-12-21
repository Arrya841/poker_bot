from pathlib import Path
import engine


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"

BOT_A = str(BASE_DIR / "player.py")
BOT_B = str(BASE_DIR / "trial_bot.py")

HANDS_PER_MATCH = 1000

SEEDS = [21, 42, 100, 2026, 9999]


# ============================================================
# RESULT DISPLAY
# ============================================================

def print_match(title, result):

    print(f"\n{title} | Seed: {result['seed']}")

    print(
        f"{'Bot':<22}"
        f"{'Bankroll':>12}"
        f"{'Hands Won':>12}"
        f"{'Bounties':>12}"
        f"{'Illegal':>10}"
        f"{'Time':>10}"
        f"  Status"
    )

    for p in result["players"]:

        print(
            f"{p['name']:<22}"
            f"{p['bankroll']:>+12}"
            f"{p['hands_won']:>12}"
            f"{p['bounty_wins']:>12}"
            f"{p['illegal']:>10}"
            f"{p['time_used']:>9.1f}s"
            f"  {p['status']}"
        )

    # Every match must conserve bankroll.
    bankroll_sum = sum(p["bankroll"] for p in result["players"])

    if bankroll_sum != 0:
        print("WARNING: Bankroll conservation check FAILED!")
        print(f"Bankroll sum: {bankroll_sum}")
    else:
        print("Bankroll conservation: OK")


# ============================================================
# AGGREGATE STATISTICS
# ============================================================

def create_stats():

    return {
        "bankroll": 0,
        "hands_won": 0,
        "bounty_wins": 0,
        "illegal": 0,
        "time_used": 0.0,
        "matches": 0,
        "timeouts": 0,
    }


def update_stats(stats, player):

    stats["bankroll"] += player["bankroll"]
    stats["hands_won"] += player["hands_won"]
    stats["bounty_wins"] += player["bounty_wins"]
    stats["illegal"] += player["illegal"]
    stats["time_used"] += player["time_used"]
    stats["matches"] += 1

    if player["status"] != "OK":
        stats["timeouts"] += 1


# ============================================================
# FINAL RESULTS
# ============================================================

def print_final_results(stats):

    print("\n" + "=" * 90)
    print("                    FINAL TOURNAMENT RESULTS")
    print("=" * 90)

    print(
        f"{'Bot':<18}"
        f"{'Bankroll':>12}"
        f"{'Hands Won':>12}"
        f"{'Bounties':>12}"
        f"{'Illegal':>10}"
        f"{'Time':>10}"
        f"{'Timeouts':>11}"
    )

    for name, s in stats.items():

        print(
            f"{name:<18}"
            f"{s['bankroll']:>+12}"
            f"{s['hands_won']:>12}"
            f"{s['bounty_wins']:>12}"
            f"{s['illegal']:>10}"
            f"{s['time_used']:>9.1f}s"
            f"{s['timeouts']:>11}"
        )

    print("=" * 90)

    total_bankroll = sum(s["bankroll"] for s in stats.values())

    print(f"\nTotal bankroll across both bots: {total_bankroll:+}")

    if total_bankroll != 0:
        print("WARNING: Overall bankroll conservation FAILED!")

    else:
        print("Overall bankroll conservation: OK")

    print("\nWINNER:")

    if stats["player"]["bankroll"] > stats["trial_bot"]["bankroll"]:
        print("player.py")

    elif stats["player"]["bankroll"] < stats["trial_bot"]["bankroll"]:
        print("trial_bot.py")

    else:
        print("DRAW")


# ============================================================
# MAIN TOURNAMENT
# ============================================================

def main():

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    stats = {
        "player": create_stats(),
        "trial_bot": create_stats(),
    }

    print("=" * 90)
    print("                  POKER BOTS HEAD-TO-HEAD")
    print("=" * 90)

    print(f"Bot A: {BOT_A}")
    print(f"Bot B: {BOT_B}")
    print(f"Hands per match: {HANDS_PER_MATCH}")
    print(f"Seeds: {SEEDS}")

    print(f"Total matches: {len(SEEDS) * 2}")
    print(f"Total hands: {len(SEEDS) * 2 * HANDS_PER_MATCH}")

    # ========================================================
    # RUN TOURNAMENT
    # ========================================================

    for seed in SEEDS:

        print("\n" + "#" * 90)
        print(f"                         SEED {seed}")
        print("#" * 90)

        # ----------------------------------------------------
        # MATCH 1: player.py vs trial_bot.py
        # ----------------------------------------------------

        log_1 = LOG_DIR / f"player_vs_trial_seed_{seed}.log"

        if log_1.exists():
            log_1.unlink()

        print("\nRunning Match 1: player.py vs trial_bot.py")

        result_1 = engine.play_match(
            BOT_A,
            BOT_B,
            seed=seed,
            num_hands=HANDS_PER_MATCH,
            log_file=str(log_1),
        )

        print_match("MATCH 1", result_1)

        # Seat 0 = player.py
        # Seat 1 = trial_bot.py

        player_a = result_1["players"][0]
        trial_b = result_1["players"][1]

        update_stats(stats["player"], player_a)
        update_stats(stats["trial_bot"], trial_b)

        # ----------------------------------------------------
        # MATCH 2: trial_bot.py vs player.py
        # ----------------------------------------------------

        log_2 = LOG_DIR / f"trial_vs_player_seed_{seed}.log"

        if log_2.exists():
            log_2.unlink()

        print("\nRunning Match 2: trial_bot.py vs player.py")

        result_2 = engine.play_match(
            BOT_B,
            BOT_A,
            seed=seed,
            num_hands=HANDS_PER_MATCH,
            log_file=str(log_2),

            # IMPORTANT:
            # Seat 0 = trial_bot.py
            # Seat 1 = player.py
            names=(
                trial_b["name"],
                player_a["name"],
            ),
        )

        print_match("MATCH 2 (SEATS SWAPPED)", result_2)

        # Correct seat assignment:
        # Seat 0 = trial_bot.py
        # Seat 1 = player.py

        trial_b_swapped = result_2["players"][0]
        player_a_swapped = result_2["players"][1]

        update_stats(stats["trial_bot"], trial_b_swapped)
        update_stats(stats["player"], player_a_swapped)

        # ----------------------------------------------------
        # SEED TOTAL
        # ----------------------------------------------------

        player_total = (
            player_a["bankroll"]
            + player_a_swapped["bankroll"]
        )

        trial_total = (
            trial_b["bankroll"]
            + trial_b_swapped["bankroll"]
        )

        print("\nSEED PAIRING TOTAL")

        print(f"player.py:    {player_total:+}")
        print(f"trial_bot.py: {trial_total:+}")

        print("\nLogs saved:")
        print(f"  {log_1}")
        print(f"  {log_2}")

    # ========================================================
    # FINAL RESULTS
    # ========================================================

    print_final_results(stats)

    print("\nAll logs saved in:")
    print(LOG_DIR)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()