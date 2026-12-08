"""GHCN-Daily parsing and unit conversion (T008, R9, FR-017). No network."""

from datetime import date

import pytest

from northline.refresh.ghcn import (
    StationMismatch,
    check_station,
    convert,
    parse_daily_csv,
    parse_stations_txt,
)

HEADER = '"STATION","DATE","LATITUDE","LONGITUDE","ELEVATION","NAME","PRCP","PRCP_ATTRIBUTES","SNOW","SNOW_ATTRIBUTES","TMAX","TMAX_ATTRIBUTES","TMIN","TMIN_ATTRIBUTES"'


def row(d, snow="", snow_attr="", tmax="", tmax_attr="", tmin="", tmin_attr=""):
    return f'"X","{d}","1","2","3","TEST, IL US","0",",,1","{snow}","{snow_attr}","{tmax}","{tmax_attr}","{tmin}","{tmin_attr}"'


SAMPLE = "\n".join(
    [
        HEADER,
        row("2024-01-01", "25", ",,7", "-6", ",,7", "-178", ",,7"),   # 25 mm -> 1.0 in; -17.8 C -> 0 F
        row("2024-01-02", "0", "T,,7", "100", ",,7", "0", ",,7"),     # trace -> 0.0 in; 10 C -> 50 F
        row("2024-01-03", "51", ",I,7", "378", ",,7", "", ""),        # QC flag -> NULL; 37.8 C -> 100 F
        # 2024-01-04 missing entirely
        row("2024-01-05", "3", ",,7", "", "", "-200", ",,7"),         # 3 mm -> 0.1 in; -20 C -> -4 F
    ]
)


def values(parsed, element):
    return {r[1]: r[3] for r in parsed.rows if r[2] == element}


def test_conversion_to_observed_us_units():
    assert convert("SNOW", 25) == 1.0
    assert convert("SNOW", 24) == 0.9
    assert convert("SNOW", 3) == 0.1
    assert convert("SNOW", 2) == 0.1  # 0.0787 in rounds to 0.1
    assert convert("SNOW", 1) == 0.0
    assert convert("TMIN", -178) == 0.0
    assert convert("TMIN", -183) == -1.0
    assert convert("TMAX", 378) == 100.0
    assert convert("TMAX", 372) == 99.0


def test_every_day_gets_a_row_and_missing_is_null():
    parsed = parse_daily_csv(SAMPLE, "X", first_date=date(2024, 1, 1))
    assert parsed.last_date == date(2024, 1, 5)
    assert len(parsed.rows) == 5 * 3
    snow = values(parsed, "SNOW")
    assert snow == {
        "2024-01-01": 1.0,
        "2024-01-02": 0.0,     # trace is a valid, below-threshold observation
        "2024-01-03": None,    # failed quality check
        "2024-01-04": None,    # not reported
        "2024-01-05": 0.1,
    }
    tmin = values(parsed, "TMIN")
    assert tmin["2024-01-01"] == 0.0 and tmin["2024-01-03"] is None and tmin["2024-01-05"] == -4.0
    assert values(parsed, "TMAX")["2024-01-03"] == 100.0


def test_quality_flag_keeps_raw_and_flag():
    parsed = parse_daily_csv(SAMPLE, "X", first_date=date(2024, 1, 1))
    flagged = [r for r in parsed.rows if r[1] == "2024-01-03" and r[2] == "SNOW"][0]
    assert flagged[3] is None and flagged[4] == 51 and flagged[5] == "I"


def test_window_start_and_end():
    parsed = parse_daily_csv(SAMPLE, "X", first_date=date(2024, 1, 2), last_date=date(2024, 1, 3))
    assert {r[1] for r in parsed.rows} == {"2024-01-02", "2024-01-03"}


STATIONS_TXT = (
    "USW00094846  41.9603  -87.9317  204.8 IL CHICAGO OHARE INTL AP                  72530\n"
    "USW00014922  44.8853  -93.2314  254.5 MN MINNEAPOLIS-ST PAUL INTL AP    GSN HCN 72658\n"
)


def test_station_list_and_name_check():
    stations = parse_stations_txt(STATIONS_TXT)
    assert stations["USW00014922"].name == "MINNEAPOLIS-ST PAUL INTL AP"
    assert check_station(stations, "USW00094846", "CHICAGO OHARE INTL AP").lat == 41.9603
    with pytest.raises(StationMismatch, match="differs"):
        check_station(stations, "USW00094846", "CHICAGO MIDWAY AP")
    with pytest.raises(StationMismatch, match="not in the NCEI"):
        check_station(stations, "USW00000000", "NOWHERE")
