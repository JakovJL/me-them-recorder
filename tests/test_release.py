import pytest

from tools.write_version_info import numeric_version, render


def test_numeric_version_maps_alpha_counter_to_windows_revision():
    assert numeric_version("0.1.0-alpha.31") == (0, 1, 0, 31)
    assert numeric_version("1.2.3") == (1, 2, 3, 0)


def test_windows_version_metadata_keeps_display_version():
    metadata = render("0.1.0-alpha.31")

    assert "filevers=(0, 1, 0, 31)" in metadata
    assert "ProductVersion', u'0.1.0-alpha.31'" in metadata
    with pytest.raises(ValueError, match="Unsupported APP_VERSION"):
        numeric_version("not-a-version")
