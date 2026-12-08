"""Deterministic synthetic fiscal document generator (seed=42, zero real PII)."""

from __future__ import annotations

import argparse
import io
import random
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw

SYNTHETIC_ISSUER_CNPJ = "99999999000100"  # SYNTHETIC_INVALID
SYNTHETIC_RECIPIENT_CNPJ = "88888888000100"  # SYNTHETIC_INVALID
SYNTHETIC_ACCESS_KEY = "13261299999999000100550010000001011000001014"


@dataclass(frozen=True, slots=True)
class SyntheticDocumentBundle:
    """In-memory deterministic synthetic DANFE PDF, PNG, and NF-e XML."""

    pdf_bytes: bytes
    png_bytes: bytes
    xml_bytes: bytes
    access_key: str
    invoice_total: Decimal


def build_synthetic_nfe_bundle(
    seed: int = 42,
    include_synthetic_gps_exif: bool = False,
) -> SyntheticDocumentBundle:
    """Generate a deterministic synthetic NF-e bundle with zero real PII."""
    rng = random.Random(seed)  # noqa: S311 - deterministic non-cryptographic fixture generator
    invoice_num = 100 + rng.randint(1, 899)
    qty = Decimal("2.0000")
    unit_price = Decimal("150.0000")
    total = (qty * unit_price).quantize(Decimal("0.0001"))

    pdf_bytes = _render_pdf(invoice_num, qty, unit_price, total)
    png_bytes = _render_png(invoice_num, total, include_synthetic_gps_exif)
    xml_bytes = _render_xml(invoice_num, qty, unit_price, total)
    return SyntheticDocumentBundle(
        pdf_bytes=pdf_bytes,
        png_bytes=png_bytes,
        xml_bytes=xml_bytes,
        access_key=SYNTHETIC_ACCESS_KEY,
        invoice_total=total,
    )


def _render_pdf(invoice_num: int, qty: Decimal, unit_price: Decimal, total: Decimal) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    lines = [
        f"DANFE SYNTHETIC_INVALID_DOC NF-e No {invoice_num} Serie 001",
        f"Chave de Acesso: {SYNTHETIC_ACCESS_KEY}",
        f"Emitente CNPJ (SYNTHETIC_INVALID): {SYNTHETIC_ISSUER_CNPJ}",
        f"Destinatario CNPJ (SYNTHETIC_INVALID): {SYNTHETIC_RECIPIENT_CNPJ}",
        f"Item 01 | Qtd: {qty} | Unit: R$ {unit_price} | Total: R$ {total}",
        f"Valor Total da Nota: R$ {total}",
    ]
    for line in lines:
        pdf.cell(0, 8, text=line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _render_png(
    invoice_num: int,
    total: Decimal,
    include_synthetic_gps_exif: bool,
) -> bytes:
    img = Image.new("RGB", (640, 240), color=(250, 250, 250))
    draw = ImageDraw.Draw(img)
    draw.text((20, 20), f"DANFE SYNTHETIC_INVALID NF-e {invoice_num}", fill=(20, 20, 20))
    draw.text((20, 60), f"CNPJ: {SYNTHETIC_ISSUER_CNPJ} (SYNTHETIC_INVALID)", fill=(20, 20, 20))
    draw.text((20, 100), f"TOTAL: R$ {total}", fill=(20, 20, 20))

    buf = io.BytesIO()
    if include_synthetic_gps_exif:
        exif = Image.Exif()
        exif[0x010F] = "SyntheticCam"
        exif[0x8825] = {
            1: "S",
            2: (Fraction(3, 1), Fraction(6, 1), Fraction(0, 1)),
            3: "W",
            4: (Fraction(60, 1), Fraction(1, 1), Fraction(0, 1)),
        }
        img.save(buf, format="JPEG", exif=exif, quality=92)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _render_xml(invoice_num: int, qty: Decimal, unit_price: Decimal, total: Decimal) -> bytes:
    xml_text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<nfeProc versao="4.00">\n'
        "  <NFe>\n"
        f'    <infNFe Id="NFe{SYNTHETIC_ACCESS_KEY}" versao="4.00">\n'
        f"      <ide><nNF>{invoice_num}</nNF><serie>1</serie></ide>\n"
        f"      <emit><CNPJ>{SYNTHETIC_ISSUER_CNPJ}</CNPJ>"
        "<xNome>SYNTHETIC_INVALID_EMIT</xNome></emit>\n"
        f"      <dest><CNPJ>{SYNTHETIC_RECIPIENT_CNPJ}</CNPJ>"
        "<xNome>SYNTHETIC_INVALID_DEST</xNome></dest>\n"
        f'      <det nItem="1"><prod><qCom>{qty}</qCom><vUnCom>{unit_price}</vUnCom>'
        f"<vProd>{total}</vProd></prod></det>\n"
        f"      <total><ICMSTot><vProd>{total}</vProd><vNF>{total}</vNF></ICMSTot></total>\n"
        "    </infNFe>\n"
        "  </NFe>\n"
        "</nfeProc>\n"
    )
    return xml_text.encode("utf-8")


def main() -> None:
    """CLI entrypoint to write synthetic fixtures into an external output directory."""
    parser = argparse.ArgumentParser(
        description="Generate deterministic synthetic fiscal fixtures."
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    bundle = build_synthetic_nfe_bundle(seed=args.seed)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "synthetic_danfe.pdf").write_bytes(bundle.pdf_bytes)
    (args.out_dir / "synthetic_danfe.png").write_bytes(bundle.png_bytes)
    (args.out_dir / "synthetic_nfe.xml").write_bytes(bundle.xml_bytes)


if __name__ == "__main__":
    main()
