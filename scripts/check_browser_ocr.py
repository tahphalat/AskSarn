"""Offline browser test or blind transcription of local PDFs, no answer files."""
import argparse
from pathlib import Path
import tempfile

from scripts.check_browser_upload import run_mode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="directory containing only test PDFs")
    parser.add_argument("--out", type=Path, help="new output path for raw results")
    args = parser.parse_args()
    if bool(args.input) != bool(args.out):
        parser.error("--input and --out must be supplied together")
    if args.input and (args.out.exists() or not args.input.is_dir()):
        parser.error("supply an input directory and a new output file")
    with tempfile.TemporaryDirectory() as root:
        run_mode(root, True, ocr=True, blind=args)


if __name__ == "__main__":
    main()
