import yaml

# Load the config.yml file
with open("config.yml", "r") as f:
    config = yaml.safe_load(f)

# Extract the fees dictionary
fees = config["fees"]

# Calculate round-trip friction percentage
friction_pct_roundtrip = 2 * (fees["taker_fee_rate"] + fees["slippage_bps"] / 10_000.0) * 100

print(f"Friction roundtrip: {friction_pct_roundtrip:.4f}%")