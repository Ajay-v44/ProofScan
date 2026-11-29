import numpy as np
import pytest

from proofscan.inspection import inspect
from proofscan.schemas import Claims, Hardware
from proofscan.services import fixture_hardware
from proofscan.suggestions import extract_claims
from proofscan.visual import cv2, process_photo


def test_inspection_uses_actual_measurements_and_bounds_requests():
    output = inspect(
        "simulator", fixture_hardware("misrepresented"), Claims(memory_gib=16, storage_gb=1000), []
    )
    assert [item.status for item in output["findings"]] == ["MISMATCH", "MISMATCH"]
    assert output["requests"] == []
    output = inspect("windows", Hardware(memory_gib=16), Claims(battery_percent=90), ["front"])
    assert output["findings"][0].status == "UNAVAILABLE"
    requests = output["requests"]
    assert len(requests) == 3
    assert len({(item.test, item.angle) for item in requests}) == len(requests)
    assert requests[0].test == "request_battery_reading"
    assert all(item.angle != "front" for item in requests)


def sample_photo() -> bytes:
    rows, cols = np.indices((480, 640))
    checker = (40 + 150 * ((rows // 12 + cols // 12) % 2)).astype(np.uint8)
    valid, encoded = cv2.imencode(".jpg", checker)
    assert valid
    return encoded.tobytes()


def test_image_quality_and_reencoding():
    photo = process_photo(sample_photo())
    assert (photo.width, photo.height) == (640, 480)
    assert len(photo.digest) == 64
    assert photo.jpeg.startswith(b"\xff\xd8")
    _, flat = cv2.imencode(".jpg", np.full((480, 640), 127, dtype=np.uint8))
    with pytest.raises(ValueError, match="blurry"):
        process_photo(flat.tobytes())
    with pytest.raises(ValueError, match="JPEG"):
        process_photo(b"invalid media")


def test_listing_suggestions_require_explicit_claims_and_show_exact_evidence():
    result = extract_claims(
        "16 GiB RAM; SSD: 1.5 TB; minimum battery health 85%. Contact: qa@example.test."
    )
    assert (result.memory_gib, result.storage_gb, result.battery_percent) == (16, 1500, 85)
    assert result.evidence == {
        "memory_gib": "16 GiB RAM",
        "storage_gb": "SSD: 1.5 TB",
        "battery_percent": "minimum battery health 85%",
    }


@pytest.mark.parametrize(
    "listing",
    [
        "Laptop with charger. Memory, storage and battery health are unknown.",
        "RAM 8 GB. RAM 32 GB. Seller is unsure which is installed.",
        "RAM 16 GB or 32 GB. SSD up to 1 TB. Battery health unknown.",
        "128 GB external SSD. 256 GB SD card. Battery charged to 95%.",
        "RAM 16 GB / 32 GB. Battery health 109%. Internal storage 0 GB.",
        "Contact qa@example.test. 16 GiB and 1 TB capacity.",
    ],
)
def test_listing_suggestions_withhold_conflicting_or_unlabelled_values(listing):
    result = extract_claims(listing)
    assert result.model_dump(exclude_none=True) == {"evidence": {}}
