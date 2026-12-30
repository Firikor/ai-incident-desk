"""Runs the desk once. Use:  python run.py"""
import os

from desk.pipeline import main

if __name__ == "__main__":
    main(os.path.dirname(os.path.abspath(__file__)))
