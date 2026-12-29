from src.analytics.statistics import frequency_by_day, frequency_by_sender
import pandas as pd


def test_frequency_calculations():
    df = pd.DataFrame({"timestamp": pd.to_datetime(["2026-12-04T08:00:00+07:00", "2026-12-04T09:00:00+07:00", "2026-12-05T09:00:00+07:00"]), "sender_name": ["An", "An", "Binh"]})
    assert frequency_by_day(df)["count"].sum() == 3
    assert frequency_by_sender(df).iloc[0]["count"] == 2
