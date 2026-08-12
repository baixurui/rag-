"""Standalone MinERU wrapper — runs in subprocess to isolate transformers version conflict."""
import subprocess
import sys

# Patch transformers before any magic-pdf import
import transformers.pytorch_utils as pt_utils
import torch

if not hasattr(pt_utils, "find_pruneable_heads_and_indices"):
    pt_utils.find_pruneable_heads_and_indices = lambda *a, **kw: ([], {})
if not hasattr(pt_utils, "meshgrid"):
    pt_utils.meshgrid = torch.meshgrid
if not hasattr(pt_utils, "prune_linear_layer"):
    pt_utils.prune_linear_layer = lambda *a, **kw: None

# Now safe to import and run
from magic_pdf.tools.common import _do_parse
from magic_pdf.libs.config_reader import read_config


def parse(file_path: str, output_dir: str, method: str = "txt") -> dict:
    config = read_config()
    result = _do_parse(
        pdf_path=file_path,
        output_dir=output_dir,
        method=method,
        start_page=0,
        end_page=None,
        debug=False,
        lang=None,
        config=config,
    )
    return result


if __name__ == "__main__":
    import argparse
    import json

    p = argparse.ArgumentParser()
    p.add_argument("input", help="Input PDF/image file")
    p.add_argument("output", help="Output directory")
    p.add_argument("--method", default="txt")
    args = p.parse_args()

    try:
        r = parse(args.input, args.output, args.method)
        print(json.dumps({"ok": True, "dir": args.output}))
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
