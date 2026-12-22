"""Tests for the compact ħΩ filter/data range graphic."""

from results_library.views.homega_graphic import homega_range_svg


def test_graphic_labels_both_ranges_and_names_the_sides():
    svg = homega_range_svg(
        {
            "bounds_hOmega_min": 10,
            "bounds_hOmega_max": 40,
            "selected_homega_min": 17,
            "selected_homega_max": 40,
        }
    )
    assert "homega-ranges" in svg
    assert ">17<" in svg
    assert ">10<" in svg
    assert svg.count(">40<") >= 2
    assert ">data<" in svg
    assert ">filter<" in svg
    assert "homega-ranges-caption" not in svg
    assert "Data ħΩ 17 to 40 MeV" in svg
    assert "filter ħΩ 10 to 40 MeV" in svg
    assert ">MeV<" in svg
    assert 'font-size="12"' in svg
    assert 'viewBox="0 0 220 44"' in svg
    assert 'preserveAspectRatio="xMinYMid meet"' in svg


def test_line_ends_at_the_outer_triangles():
    svg = homega_range_svg(
        {
            "bounds_hOmega_min": 10,
            "bounds_hOmega_max": 40,
            "selected_homega_min": 17,
            "selected_homega_max": 36,
        }
    )
    # Union is 10 to 40, so the line runs from the left triangle to the right one.
    assert 'x1="5.5"' in svg
    assert 'x2="214.5"' in svg


def test_graphic_stays_readable_when_ranges_coincide():
    svg = homega_range_svg(
        {
            "bounds_hOmega_min": 13,
            "bounds_hOmega_max": 40,
            "selected_homega_min": 13,
            "selected_homega_max": 40,
        }
    )
    assert svg.count(">13<") >= 2
    assert svg.count(">40<") >= 2


def test_legacy_graphic_draws_only_the_filter():
    svg = homega_range_svg(
        {
            "bounds_hOmega_min": 8,
            "bounds_hOmega_max": 40,
        }
    )
    assert ">8<" in svg
    assert ">40<" in svg
    assert "data range not stored" in svg
    assert ">, MeV<" in svg
    assert ">data<" not in svg
    assert ">filter<" in svg


def test_one_sided_filter_does_not_invent_a_limit():
    svg = homega_range_svg(
        {
            "bounds_hOmega_min": 8,
            "selected_homega_min": 10,
            "selected_homega_max": 30,
        }
    )
    assert ">8<" in svg
    assert ">10<" in svg
    assert ">30<" in svg
    assert svg.count("<polygon") == 3
