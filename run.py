"""Runs the desk once. Use:  python run.py"""
import os

from desk.pipeline import main

if __name__ == "__main__":
    ran = main(os.path.dirname(os.path.abspath(__file__)))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"ran={'yes' if ran else 'no'}\n")
