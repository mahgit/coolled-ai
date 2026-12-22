"""Helpers for image dimensions supplied on the command line."""

import argparse


def parse_size(value: str) -> tuple[int, int]:
    try:
        width_text, height_text = value.lower().split("x", maxsplit=1)
        size = (int(width_text), int(height_text))
    except ValueError as error:
        raise argparse.ArgumentTypeError("Size must be WIDTHxHEIGHT, e.g. 64x16.") from error

    if any(dimension <= 0 for dimension in size):
        raise argparse.ArgumentTypeError("Width and height must be positive.")
    return size


def validate_size(size: tuple[int, int]) -> None:
    if any(dimension <= 0 for dimension in size):
        raise ValueError("Width and height must be positive.")


def format_size(size: tuple[int, int]) -> str:
    return f"{size[0]}x{size[1]}"
