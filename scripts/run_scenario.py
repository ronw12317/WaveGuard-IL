"""CLI: python scripts/run_scenario.py 8   (same data and model as the web app)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import data  # noqa: E402
from app.model.risk import RiskLevel, assess_all  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")   # Hebrew names on a Windows console
try:
    height = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    results = assess_all(data.settlements(), height)
except ValueError as e:
    sys.exit(f"Error: {e}")

print(f"Scenario: {height} m wave at the coast\n")
for level in (RiskLevel.EVACUATE_NOW, RiskLevel.PARTIAL, RiskLevel.STANDBY):
    group = sorted((a for a in results if a.level is level), key=lambda a: -(a.evacuees or 0))
    print(f"{level.value} ({len(group)})")
    for a in group:
        people = "population unknown" if a.evacuees is None else f"~{a.evacuees:,} people"
        print(f"  {a.flooded_share:4.0%} flooded  {people:20} {a.settlement.name}")
print(f"\nTotal to evacuate: ~{sum(a.evacuees or 0 for a in results):,}")
