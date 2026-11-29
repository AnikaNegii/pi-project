"""
Test the Pi's connection to Supabase.

Usage:
    python3 supabase_test.py <table_name>

Reads SUPABASE_URL and SUPABASE_KEY from ~/.supabase_env and prints
the first 5 rows of the table. Uses only `requests` (no supabase package).
"""

import json
import sys
from pathlib import Path

import requests


def load_env(path=Path.home() / ".supabase_env"):
    env = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def headers(key):
    h = {"apikey": key, "Content-Type": "application/json"}
    if not key.startswith("sb_"):          # legacy anon / service_role JWT keys
        h["Authorization"] = f"Bearer {key}"
    return h


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 supabase_test.py <table_name>")
    table = sys.argv[1]

    env = load_env()
    url = env["SUPABASE_URL"].rstrip("/")
    key = env["SUPABASE_KEY"]

    r = requests.get(f"{url}/rest/v1/{table}", headers=headers(key),
                     params={"select": "*", "limit": 5}, timeout=10)
    print("Status:", r.status_code)
    try:
        print(json.dumps(r.json(), indent=2))
    except ValueError:
        print(r.text)

    if r.status_code == 200 and r.json() == []:
        print("\nConnected, but got 0 rows. Either the table is empty, or your "
              "Row Level Security rules don't let this key read it.")


if __name__ == "__main__":
    main()
