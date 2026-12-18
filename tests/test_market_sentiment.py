import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd

from utils.market_sentiment import MarketSentiment


class FrozenDateTime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 17, 9, 30, tzinfo=tz)


def frozen_clock(hour):
    class Clock(FrozenDateTime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, hour - 8, 30, tzinfo=tz)

    return SimpleNamespace(
        datetime=Clock,
        timedelta=datetime.timedelta,
        timezone=datetime.timezone,
    )


def test_stale_margin_data_estimates_latest_completed_trading_day():
    dates = pd.to_datetime(['2026-11-05', '2026-11-06', '2026-12-16', '2026-12-17'])
    cache = pd.DataFrame(
        {
            'turnover_trillion': [1.0],
            'margin_buy': [50_000_000_000.0],
            'is_simulated': [False],
        },
        index=dates[:1],
    )
    turnover = pd.Series([1.1, 1.2, 1.3], index=dates[1:])
    margin = pd.Series([50_000_000_000.0], index=dates[:1])
    sentiment = MarketSentiment()

    with (
        patch('utils.market_sentiment.datetime', frozen_clock(9)),
        patch.object(sentiment, 'load_cache', return_value=cache),
        patch.object(sentiment, 'save_cache'),
        patch.object(sentiment, 'get_sh_sz_turnover', return_value=turnover),
        patch.object(sentiment, 'get_margin_buy', return_value=margin),
    ):
        result = sentiment.get_temperature_data(force_refresh=True)

    assert result.index[-1] == pd.Timestamp('2026-12-16')
    assert pd.Timestamp('2026-12-17') not in result.index
    assert bool(result.loc['2026-12-16', 'is_simulated'])
    assert result.loc['2026-12-16', 'margin_ratio_pct'] == 5.0


def test_stale_margin_data_estimates_today_after_close():
    dates = pd.to_datetime(['2026-11-05', '2026-12-16', '2026-12-17'])
    cache = pd.DataFrame(
        {
            'turnover_trillion': [1.0],
            'margin_buy': [50_000_000_000.0],
            'is_simulated': [False],
        },
        index=dates[:1],
    )
    turnover = pd.Series([1.2, 1.3], index=dates[1:])
    margin = pd.Series([50_000_000_000.0], index=dates[:1])
    sentiment = MarketSentiment()

    with (
        patch('utils.market_sentiment.datetime', frozen_clock(15)),
        patch.object(sentiment, 'load_cache', return_value=cache),
        patch.object(sentiment, 'save_cache'),
        patch.object(sentiment, 'get_sh_sz_turnover', return_value=turnover),
        patch.object(sentiment, 'get_margin_buy', return_value=margin),
    ):
        result = sentiment.get_temperature_data(force_refresh=True)

    assert result.index[-1] == pd.Timestamp('2026-12-17')
    assert bool(result.loc['2026-12-17', 'is_simulated'])
    assert result.loc['2026-12-17', 'margin_ratio_pct'] == 5.0


def test_actual_previous_day_margin_is_not_marked_as_estimated():
    dates = pd.to_datetime(['2026-11-05', '2026-12-16', '2026-12-17'])
    cache = pd.DataFrame(
        {
            'turnover_trillion': [1.0],
            'margin_buy': [50_000_000_000.0],
            'is_simulated': [False],
        },
        index=dates[:1],
    )
    turnover = pd.Series([1.2, 1.3], index=dates[1:])
    margin = pd.Series([50_000_000_000.0, 60_000_000_000.0], index=dates[[0, 1]])
    sentiment = MarketSentiment()

    with (
        patch('utils.market_sentiment.datetime', frozen_clock(9)),
        patch.object(sentiment, 'load_cache', return_value=cache),
        patch.object(sentiment, 'save_cache'),
        patch.object(sentiment, 'get_sh_sz_turnover', return_value=turnover),
        patch.object(sentiment, 'get_margin_buy', return_value=margin),
    ):
        result = sentiment.get_temperature_data(force_refresh=True)

    assert result.index[-1] == pd.Timestamp('2026-12-16')
    assert not bool(result.loc['2026-12-16', 'is_simulated'])
    assert result.loc['2026-12-16', 'margin_ratio_pct'] == 5.0


def test_margin_api_converts_yi_to_yuan():
    response = Mock()
    response.json.return_value = {
        'success': True,
        'result': {
            'pages': 1,
            'data': [
                {'STATISTICS_DATE': '2026-12-16 00:00:00', 'FIN_BUY_AMT': 1387.64961428},
                {'STATISTICS_DATE': '2026-12-15 00:00:00', 'FIN_BUY_AMT': 1271.21565781},
            ],
        },
    }
    sentiment = MarketSentiment()

    with patch('utils.market_sentiment.requests.get', return_value=response):
        result = sentiment.get_margin_buy()

    assert result.loc['2026-12-16'] == 138_764_961_428.0
    assert result.index[-1] == pd.Timestamp('2026-12-16')
