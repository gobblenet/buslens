import pytest

from buslens.bus.frame import CanFrame, Direction
from buslens.filters.model import (
    AppliedFilters,
    FilterEntry,
    NamedFilter,
    from_dict,
    is_blocked,
    to_dict,
)


def STD(i):
    return CanFrame(0.0, i, False, False, 8, bytes(8))


def EXT(i):
    return CanFrame(0.0, i, True, False, 8, bytes(8))


def test_disabled_never_blocks():
    lib = [NamedFilter("only", "pass", [FilterEntry(0x123, 0x123)])]
    assert not is_blocked(STD(0x200), AppliedFilters(["only"], enabled=False), lib)


def test_enabled_with_no_filters_never_blocks():
    assert not is_blocked(STD(0x200), AppliedFilters([], enabled=True), [])


def test_pass_filter():
    lib = [NamedFilter("only", "pass", [FilterEntry(0x123, 0x123)])]
    on = AppliedFilters(["only"], True)
    assert not is_blocked(STD(0x123), on, lib) and is_blocked(STD(0x200), on, lib)


def test_stop_filter_range():
    lib = [NamedFilter("noise", "stop", [FilterEntry(0x700, 0x7FF)])]
    on = AppliedFilters(["noise"], True)
    assert is_blocked(STD(0x7DF), on, lib) and not is_blocked(STD(0x123), on, lib)


def test_first_matching_filter_wins_else_last_filter_type_decides():
    lib = [NamedFilter("stop1xx", "stop", [FilterEntry(0x100, 0x1FF)]),
           NamedFilter("pass150", "pass", [FilterEntry(0x150, 0x150)])]
    on = AppliedFilters(["stop1xx", "pass150"], True)
    assert is_blocked(STD(0x150), on, lib)        # stop1xx matched first
    assert is_blocked(STD(0x300), on, lib)        # nothing matched; last filter is pass -> blocked


def test_id_type_and_missing_and_disabled_filters():
    lib = [NamedFilter("stdonly", "stop", [FilterEntry(0x123, 0x123, id_type="std")]),
           NamedFilter("off", "stop", [FilterEntry(0, 0x1FFFFFFF)], enabled=False)]
    on = AppliedFilters(["missing", "stdonly", "off"], True)
    assert is_blocked(STD(0x123), on, lib) and not is_blocked(EXT(0x123), on, lib)


def test_entry_msg_type_direction_channel():
    rtr = CanFrame(0.0, 0x123, False, True, 0, b"")
    tx = CanFrame(0.0, 0x123, False, False, 8, bytes(8), direction=Direction.TX)
    ch2 = CanFrame(0.0, 0x123, False, False, 8, bytes(8), channel=2)
    assert FilterEntry(0x123, 0x123, msg_type="rtr").matches(rtr)
    assert not FilterEntry(0x123, 0x123, msg_type="data").matches(rtr)
    assert FilterEntry(0x123, 0x123, direction="tx").matches(tx)
    assert not FilterEntry(0x123, 0x123, direction="rx").matches(tx)
    assert FilterEntry(0x123, 0x123, channel=2).matches(ch2)
    assert not FilterEntry(0x123, 0x123, channel=1).matches(ch2)
    assert FilterEntry(0x123, 0x123, channel=None).matches(ch2)


@pytest.mark.parametrize("obj", [
    FilterEntry(0x700, 0x7FF, "std", "data", "rx", 1, "Diag"),
    NamedFilter("n", "stop", [FilterEntry(1, 2), FilterEntry(3, 3, message_name="M")], enabled=False),
    AppliedFilters(["a", "b"], True),
])
def test_dict_round_trip(obj):
    assert from_dict(type(obj), to_dict(obj)) == obj


def test_pgn_entry_matches_any_source_address():
    from buslens.filters.model import FilterEntry, from_dict, to_dict
    dm1 = FilterEntry(0x18FECA00, 0x18FECA00, "ext", message_name="DM1", pgn=0xFECA)
    from_tcm = CanFrame(0, 0x18FECA03, True, False, 8, bytes(8))
    from_abs = CanFrame(0, 0x18FECA0B, True, False, 8, bytes(8))
    other = CanFrame(0, 0x18FEF100, True, False, 8, bytes(8))
    std = CanFrame(0, 0x0CA, False, False, 8, bytes(8))
    assert dm1.matches(from_tcm) and dm1.matches(from_abs)
    assert not dm1.matches(other) and not dm1.matches(std)
    assert from_dict(FilterEntry, to_dict(dm1)) == dm1
    assert from_dict(FilterEntry, {"id_from": 1, "id_to": 2}).pgn is None  # older workspaces
