import argparse
from datetime import datetime
from itertools import combinations
from pathlib import Path

import engine


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
HANDS_PER_MATCH = 1000
SEEDS = (21, 42, 100, 2026, 9999)


def discover_bots():
    bots = sorted(BASE_DIR.glob("player*.py"))
    if len(bots) < 2:
        raise RuntimeError(
            f"Expected at least two player*.py bot files in {BASE_DIR}, found {len(bots)}."
        )
    return bots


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


def print_match(title, result):
    print(f"\n{title} | Seed: {result['seed']}")
    print(
        f"{'Bot':<18}{'Bankroll':>12}{'Hands Won':>12}"
        f"{'Bounties':>12}{'Illegal':>10}{'Time':>10}  Status"
    )

    for player in result["players"]:
        print(
            f"{player['name']:<18}{player['bankroll']:>+12}"
            f"{player['hands_won']:>12}{player['bounty_wins']:>12}"
            f"{player['illegal']:>10}{player['time_used']:>9.1f}s"
            f"  {player['status']}"
        )

    bankroll_sum = sum(player["bankroll"] for player in result["players"])
    if bankroll_sum != 0:
        print(f"WARNING: Match bankroll conservation failed ({bankroll_sum:+}).")


def ranking_key(stats):
    return (
        stats["bankroll"],
        stats["hands_won"],
        stats["bounty_wins"],
        -stats["illegal"],
        -stats["timeouts"],
        -stats["time_used"],
    )


def print_final_results(stats):
    print("\n" + "=" * 92)
    print("                    FINAL TOURNAMENT STANDINGS")
    print("=" * 92)
    print(
        f"{'Rank':<7}{'Bot':<18}{'Bankroll':>12}{'Hands Won':>12}"
        f"{'Bounties':>12}{'Illegal':>10}{'Timeouts':>11}{'Matches':>10}"
    )

    standings = sorted(stats.items(), key=lambda item: ranking_key(item[1]), reverse=True)
    for rank, (name, result) in enumerate(standings, start=1):
        print(
            f"{rank:<7}{name:<18}{result['bankroll']:>+12}"
            f"{result['hands_won']:>12}{result['bounty_wins']:>12}"
            f"{result['illegal']:>10}{result['timeouts']:>11}"
            f"{result['matches']:>10}"
        )

    total_bankroll = sum(result["bankroll"] for result in stats.values())
    print("=" * 92)
    print(f"Total bankroll across all bots: {total_bankroll:+}")
    if total_bankroll != 0:
        print("WARNING: Overall bankroll conservation failed.")
    else:
        print("Overall bankroll conservation: OK")

    best_score = ranking_key(standings[0][1])
    winners = [name for name, result in standings if ranking_key(result) == best_score]
    if len(winners) == 1:
        print(f"\nWINNER: {winners[0]}.py")
    else:
        print(f"\nTIE: {', '.join(name + '.py' for name in winners)}")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run every player*.py bot against every other bot."
    )
    parser.add_argument(
        "--hands",
        type=int,
        default=HANDS_PER_MATCH,
        help=f"hands per match (default: {HANDS_PER_MATCH})",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=SEEDS,
        help="deal seeds to use (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    if args.hands <= 0:
        parser.error("--hands must be greater than zero")

    bots = discover_bots()
    stats = {bot.stem: create_stats() for bot in bots}
    run_log_dir = LOG_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_log_dir.mkdir(parents=True, exist_ok=False)

    pairings = list(combinations(bots, 2))
    matches_per_pair = len(args.seeds) * 2
    print("=" * 92)
    print("                       POKER BOTS ROUND-ROBIN")
    print("=" * 92)
    print("Competitors: " + ", ".join(f"{bot.name}" for bot in bots))
    print(f"Unique pairings: {len(pairings)}")
    print(f"Seeds: {args.seeds}")
    print(f"Hands per match: {args.hands}")
    print(f"Total matches: {len(pairings) * matches_per_pair}")
    print(f"Logs: {run_log_dir}")

    for bot_a, bot_b in pairings:
        name_a, name_b = bot_a.stem, bot_b.stem
        pairing_bankroll = {name_a: 0, name_b: 0}
        print(f"\n{'#' * 92}\nPAIRING: {bot_a.name} vs {bot_b.name}\n{'#' * 92}")

        for seed in args.seeds:
            for seat_order, (first, second) in enumerate(
                ((bot_a, bot_b), (bot_b, bot_a)), start=1
            ):
                log_file = run_log_dir / (
                    f"{first.stem}_vs_{second.stem}_seed_{seed}_seat_{seat_order}.log"
                )
                result = engine.play_match(
                    str(first),
                    str(second),
                    seed=seed,
                    num_hands=args.hands,
                    log_file=str(log_file),
                    names=(first.stem, second.stem),
                )
                print_match(
                    f"{first.stem} vs {second.stem} (seat order {seat_order})",
                    result,
                )

                for player in result["players"]:
                    update_stats(stats[player["name"]], player)
                    pairing_bankroll[player["name"]] += player["bankroll"]

        print("\nPAIRING TOTAL")
        for name, bankroll in pairing_bankroll.items():
            print(f"{name}.py: {bankroll:+}")

    print_final_results(stats)
    print(f"\nAll logs saved in: {run_log_dir}")


if __name__ == "__main__":
    main()
