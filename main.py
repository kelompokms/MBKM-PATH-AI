"""CLI entrypoint untuk menjalankan pipeline `educational_illustrator`.

Contoh pemakaian:
    python main.py --file materi.pdf --jenjang SMP --mapel "Sains/IPA" --num-images 2
    python main.py --regenerate "Clean isometric diagram..." --aspect-ratio 16:9
"""

from __future__ import annotations

import argparse
import json
import sys

from educational_illustrator.pipeline import (
    create_illustrations_from_file,
    regenerate_with_edit,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Educational Illustrator — Ubah materi ajar guru menjadi ilustrasi "
            "edukasi 2K menggunakan Gemini 2.5 Flash + Seedream 5.0 Flash."
        )
    )
    parser.add_argument("--file", type=str, help="Path berkas materi (PDF/DOCX/PPTX/TXT/Gambar)")
    parser.add_argument("--jenjang", type=str, default="SMP", help="SD, SMP, SMA, atau Umum")
    parser.add_argument(
        "--mapel",
        type=str,
        default="Sains/IPA",
        help="Sains/IPA, Matematika, Sosial/Sejarah, Bahasa/Sastra, atau Umum",
    )
    parser.add_argument(
        "--num-images",
        type=int,
        default=1,
        help="Jumlah ilustrasi yang dibuat (1-3)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="output_illustrations",
        help="Folder penyimpanan gambar hasil render",
    )
    parser.add_argument(
        "--regenerate",
        type=str,
        help="Mode revisi: langsung render ulang dari prompt bahasa Inggris yang disunting",
    )
    parser.add_argument(
        "--aspect-ratio",
        type=str,
        default="16:9",
        choices=["16:9", "1:1", "4:3"],
        help="Rasio aspek khusus mode --regenerate",
    )
    return parser


def main() -> int:
    args = _build_parser().parse_args()

    if args.regenerate:
        image_path = regenerate_with_edit(
            edited_prompt=args.regenerate,
            aspect_ratio=args.aspect_ratio,
            output_dir=args.output_dir,
        )
        print(json.dumps({"image_path": image_path}, ensure_ascii=False, indent=2))
        return 0

    if not args.file:
        print("Harap berikan --file <path> atau --regenerate <prompt>.", file=sys.stderr)
        return 2

    results = create_illustrations_from_file(
        file_path=args.file,
        jenjang=args.jenjang,
        mapel=args.mapel,
        num_images=args.num_images,
        output_dir=args.output_dir,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
