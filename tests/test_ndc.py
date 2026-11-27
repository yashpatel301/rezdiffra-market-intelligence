import pytest

from rezdiffra.ndc import NdcError, labeler_code, to_ndc11


def test_rezdiffra_package_ndcs_match_medicaid_11_digit_form():
    assert to_ndc11("82576-060-30") == "82576006030"
    assert to_ndc11("82576-080-30") == "82576008030"
    assert to_ndc11("82576-080-90") == "82576008090"
    assert to_ndc11("82576-100-30") == "82576010030"
    assert to_ndc11("82576-100-90") == "82576010090"


def test_eleven_digit_values_are_unchanged():
    assert to_ndc11("82576008030") == "82576008030"
    assert labeler_code("82576008030") == "82576"


def test_other_fda_segment_shapes():
    assert to_ndc11("0002-1433-80") == "00002143380"
    assert to_ndc11("12345-6789-0") == "12345678900"


def test_invalid_ndc_is_rejected():
    with pytest.raises(NdcError):
        to_ndc11("not-an-ndc")
