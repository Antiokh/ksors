"""Prepare WebP derivatives without modifying the original Directus export."""
import argparse
import hashlib
import io
import json
import warnings
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageOps, ImageCms, UnidentifiedImageError


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def convert(data, quality=82, max_side=2400):
    """Return (WebP bytes or None, reason). Never overwrite the source."""
    if not 1 <= quality <= 100 or not 1 <= max_side <= 16383:
        raise ValueError("Invalid quality or max_side")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(data)) as original:
                fmt = original.format
                if getattr(original, "n_frames", 1) != 1:
                    return None, "multiframe"
                if fmt not in {"JPEG", "PNG"}:
                    return None, "format_preserved"
                image = ImageOps.exif_transpose(original)
                icc = image.info.get("icc_profile")
                if image.mode == "CMYK":
                    if not icc:
                        return None, "unprofiled_cmyk"
                    image = ImageCms.profileToProfile(
                        image, io.BytesIO(icc), ImageCms.createProfile("sRGB"),
                        outputMode="RGB")
                    icc = None
                elif image.mode not in {"RGB", "RGBA", "L", "LA", "P", "1"}:
                    return None, "unsupported_pixel_mode"
                alpha = "A" in image.getbands() or "transparency" in image.info
                image = image.convert("RGBA" if alpha else "RGB")
                # PNG artwork and scans retain full pixel dimensions.
                if fmt == "JPEG":
                    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
                # Do not propagate EXIF/XMP or GPS. Keep compatible ICC profiles.
                options = {"quality": quality, "method": 6, "lossless": fmt == "PNG"}
                if icc:
                    # RGB and grayscale profiles are not interchangeable after conversion.
                    if original.mode in {"RGB", "RGBA"}:
                        options["icc_profile"] = icc
                    else:
                        return None, "profile_preserved"
                image.info.clear()
                output = io.BytesIO()
                image.save(output, format="WEBP", **options)
                result = output.getvalue()
                if len(result) >= len(data):
                    return None, "no_size_gain"
                return result, "webp"
        except UnidentifiedImageError:
            return None, "unrecognized_format"


def prepare(snapshot, out, quality=82, max_side=2400):
    snapshot, out = Path(snapshot), Path(out)
    metadata = json.loads((snapshot / "directus_files.json").read_text(encoding="utf-8-sig"))
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for record in metadata:
        row = {"directus_id": record.get("id"), "filename": record.get("filename_download"),
               "mime": record.get("type")}
        try:
            ident = str(UUID(record["id"]))
            source = snapshot / "media" / ident
            data = source.read_bytes()
            row.update(source_sha256=sha256(data), source_bytes=len(data),
                       output_bytes=len(data), output_sha256=sha256(data),
                       source_path=str(source.resolve()), upload_mime=record.get("type"),
                       upload_filename=record.get("filename_download"))
            if (record.get("type") or "").lower() not in {"image/jpeg", "image/png"}:
                row["reason"] = "format_preserved"
            else:
                candidate, reason = convert(data, quality, max_side)
                row["reason"] = reason
                if candidate is not None:
                    digest = sha256(candidate)
                    filename = digest + ".webp"
                    target = out / filename
                    if not target.exists():
                        target.write_bytes(candidate)
                    stem = Path(record.get("filename_download") or ident).stem
                    row.update(derivative=filename, output_sha256=digest,
                               output_bytes=len(candidate), upload_mime="image/webp",
                               upload_filename=stem + ".webp")
        except Exception as exc:
            row["error"] = str(exc)
        rows.append(row)
    errors = sum("error" in r for r in rows)
    before = sum(r.get("source_bytes", 0) for r in rows)
    after = sum(r.get("output_bytes", 0) for r in rows)
    report = {"complete": not errors, "quality": quality, "max_photo_side": max_side,
              "files": len(rows), "converted": sum("derivative" in r for r in rows),
              "errors": errors, "source_bytes": before, "output_bytes": after,
              "saved_bytes": before - after, "items": rows}
    (out / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "items"}, indent=2))
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", default="data/current")
    parser.add_argument("--out", default="data/optimized")
    parser.add_argument("--quality", type=int, choices=range(1, 101), default=82)
    parser.add_argument("--max-side", type=int, default=2400)
    args = parser.parse_args()
    return prepare(args.snapshot, args.out, args.quality, args.max_side)


if __name__ == "__main__":
    raise SystemExit(main())
