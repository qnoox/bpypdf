from __future__ import annotations

import io

import pytest

from bpypdf import PdfReader
from samples import deflate, obj, pages

Image = pytest.importorskip("PIL.Image")


def page(image: bytes, more: dict | None = None):
    r = PdfReader(pages("q 9 0 0 9 0 0 cm /Im0 Do Q", page="/Resources<</XObject<</Im0 50 0 R>>>>", more={50: image, **(more or {})}))
    return r.pages[0]


def head(w: int, h: int, rest: str) -> dict[str, str]:
    return {"Type": "/XObject", "Subtype": "/Image", "Width": str(w), "Height": str(h) + rest}


@pytest.mark.parametrize(("space", "bits", "data", "mode", "pixels"), [
    ("/DeviceRGB", 8, bytes([255, 0, 0, 0, 255, 0]), "RGB", [(255, 0, 0), (0, 255, 0)]),
    ("/DeviceGray", 8, bytes([0, 200]), "L", [0, 200]),
    ("/DeviceGray", 1, bytes([0b01000000]), "L", [0, 255]),
    ("[/Indexed/DeviceRGB 1<0A141E 28323C>]", 8, bytes([1, 0]), "RGB", [(40, 50, 60), (10, 20, 30)]),
    ("[/ICCBased 51 0 R]", 8, bytes([1, 2, 3, 4, 5, 6]), "RGB", [(1, 2, 3), (4, 5, 6)]),
    ("[/CalGray<<>>]", 4, bytes([0x0F]), "L", [0, 255]),
])  # fmt: skip
def test_pixels_become_png(space, bits, data, mode, pixels):
    body = obj(data, **head(2, 1, f"/ColorSpace {space}/BitsPerComponent {bits}"))
    (image,) = page(body, {51: obj(b"icc", N="3")}).images
    assert (image.extension, image.name, image.width, image.height) == ("png", "Im0.png", 2, 1)
    got = image.image.convert(mode)
    assert [got.getpixel((x, 0)) for x in range(2)] == pixels


def test_flate_with_predictor():
    raw = bytes(range(12))
    rows = b"\x01" + bytes([raw[0], *(raw[i] - (raw[i - 3] if i > 2 else 0) & 255 for i in range(1, 6))])
    rows += b"\x02" + bytes((b - a) & 255 for a, b in zip(raw[:6], raw[6:]))
    body = deflate(rows).replace(b"<<", b"<</Type/XObject/Subtype/Image/Width 2/Height 2/ColorSpace/DeviceRGB/BitsPerComponent 8"
                                        b"/DecodeParms<</Predictor 15/Colors 3/Columns 2>>", 1)  # fmt: skip
    (image,) = page(body).images
    assert image.image.convert("RGB").tobytes() == raw


def test_jpeg_is_passed_through():
    f = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 40)).save(f, "JPEG")
    body = obj(f.getvalue(), **head(8, 8, "/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/DCTDecode"))
    p = page(body)
    assert p.images[0].extension == "jpg" and p.images["Im0"].data == f.getvalue()
    assert p.images.keys() == ["Im0"]
    with pytest.raises(KeyError):
        p.images["Im1"]


def test_cmyk_becomes_rgb():
    body = obj(bytes([0, 255, 255, 0, 0, 0, 0, 255]), **head(2, 1, "/ColorSpace/DeviceCMYK/BitsPerComponent 8"))
    (image,) = page(body).images
    assert image.extension == "png"
    assert [image.image.getpixel((x, 0)) for x in (0, 1)] == [(255, 0, 0), (0, 0, 0)]


def test_fax_becomes_tiff():
    f = io.BytesIO()
    art = Image.new("1", (32, 8), 0)
    art.putpixel((5, 3), 1)
    art.save(f, "TIFF", compression="group4", strip_size=10**6)
    t = Image.open(io.BytesIO(f.getvalue()))
    assert t.tag_v2[262] == 1  # Pillow stores 0 as black, which a PDF takes for white.
    at, size = t.tag_v2[273][0], t.tag_v2[279][0]
    data = f.getvalue()[at : at + size]
    parms = "/ColorSpace/DeviceGray/BitsPerComponent 1/Filter/CCITTFaxDecode/DecodeParms<</K -1/Columns 32/Rows 8>>"
    (image,) = page(obj(data, **head(32, 8, parms))).images
    got = image.image.convert("1")
    assert got.size == (32, 8) and (got.getpixel((5, 3)) == 0) and got.getpixel((0, 0)) == 255


def test_inline_images():
    content = b"q BI /W 2 /H 1 /CS /RGB /BPC 8 ID \x01\x02\x03EI\x05 EI Q BT /F1 9 Tf 9 9 Td (after) Tj ET"
    p = PdfReader(pages(content)).pages[0]
    (image,) = p.images
    assert image.image.convert("RGB").tobytes() == b"\x01\x02\x03EI\x05" and image.indirect_reference is None
    assert p.extract_text() == "after"


def test_images_inside_forms_and_no_images():
    inner = obj(b"/Im1 Do", Subtype="/Form", BBox="[0 0 1 1]", Resources="<</XObject<</Im1 51 0 R/Again 50 0 R>>>>")
    p = page(inner, {51: obj(b"\x07", **head(1, 1, "/ColorSpace/DeviceGray/BitsPerComponent 8"))})
    assert [i.image.getpixel((0, 0)) for i in p.images] == [7]
    assert len(PdfReader(pages("")).pages[0].images) == 0


@pytest.mark.parametrize("rest", [
    "/ColorSpace/DeviceRGB/BitsPerComponent 8", "/BitsPerComponent 0", "/ColorSpace[/Indexed]/BitsPerComponent 8", "/ColorSpace 50 0 R",
    "/ColorSpace[/Separation/X/DeviceRGB<<>>]/BitsPerComponent 8", "/BitsPerComponent 99", "/ColorSpace[/Indexed/DeviceRGB 255 50 0 R]/BitsPerComponent 8",
])  # fmt: skip
@pytest.mark.parametrize("size", [(2, 2), (0, 0), (-1, 5), (2**31, 2**31)])
def test_broken_images(rest, size):
    """Short data, impossible sizes and odd colour spaces give a file or an error, never a crash."""
    from bpypdf import errors

    for image in page(obj(b"\x01\x02", **head(*size, rest))).images:
        try:
            assert isinstance(image.data, bytes)
        except errors.BloodTrapError:
            raise
        except errors.PyPdfError:
            pass


def test_a_pdf_cannot_put_a_path_in_an_image_name(tmp_path):
    for name in ("/a#2F..#2F..#2Fevil", "/..#5C..#5Cevil", "/#2Fetc#2Fevil", "/#2E#2E", "/a#00#0A#1Bb", "/" + "x" * 5000):
        r = PdfReader(
            pages(
                "",
                page=f"/Resources<</XObject<<{name} 50 0 R>>>>",
                more={50: obj(b"abc", **head(1, 1, "/ColorSpace/DeviceRGB/BitsPerComponent 8"))},
            )
        )
        (image,) = r.pages[0].images
        assert not set(image.name) & set("/\\:\0\n\x1b") and not image.name.startswith(".") and len(image.name) < 120
        (tmp_path / image.name).write_bytes(image.data)
        assert (tmp_path / image.name).parent == tmp_path
