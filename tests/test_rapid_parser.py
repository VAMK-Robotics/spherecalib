import pytest

from spherecalib.rws.rapid_parser import (RapidParseError, fmt_num, parse_robtarget_array, parse_tooldata,
                                          parse_value)

RT = "[[512.3,10.1,700],[0.7071068,0,0.7071068,0],[0,-1,0,1],[9E+09,9E+09,9E+09,9E+09,9E+09,9E+09]]"


def test_parse_scalars_and_nesting():
    assert parse_value("[1, -2.5e-3, TRUE, FALSE, \"a\"\"b\"]") == [1.0, -0.0025, True, False, 'a"b']


def test_robtarget_array():
    arr = parse_robtarget_array(f"[{RT},{RT}]")
    assert len(arr) == 2
    assert arr[0].trans == (512.3, 10.1, 700.0)
    assert arr[1].extax[0] == 9e9


def test_single_robtarget():
    assert len(parse_robtarget_array(RT)) == 1


def test_tooldata_roundtrip():
    s = "[TRUE,[[1.5,-0.25,180.123456],[1,0,0,0]],[0.5,[0,0,80],[1,0,0,0],0,0,0]]"
    td = parse_tooldata(s)
    assert td.robhold and td.mass == 0.5
    assert td.to_rapid("tProbe") == (
        "PERS tooldata tProbe:=[TRUE,[[1.5,-0.25,180.123],[1,0,0,0]],[0.5,[0,0,80],[1,0,0,0],0,0,0]];")


@pytest.mark.parametrize("bad", ["[1,2", "[1;2]", "[[1,2,3],[1,0,0,0]] x"])
def test_errors(bad):
    with pytest.raises(RapidParseError):
        parse_value(bad)


def test_fmt_num():
    assert fmt_num(-0.0001, 3) == "0"
    assert fmt_num(9e9) == "9E+09"
    assert fmt_num(0.70710678) == "0.70710678"
