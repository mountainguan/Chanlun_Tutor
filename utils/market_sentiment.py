import pandas as pd
import requests
import datetime
import math
import time
import urllib3
import os
import json
from zoneinfo import ZoneInfo

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class MarketSentiment:
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 Edg/144.0.0.0"
        }
        self.data_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data')
        if not os.path.exists(self.data_dir):
            os.makedirs(self.data_dir)
        self.cache_file = os.path.join(self.data_dir, 'market_sentiment_cache.csv')
        self.fetch_log_file = os.path.join(self.data_dir, 'market_fetch_log.json')
    
    def _get_fetch_log_time(self):
        if os.path.exists(self.fetch_log_file):
            try:
                with open(self.fetch_log_file, 'r') as f:
                    log = json.load(f)
                    return log.get('last_market_sentiment_fetch')
            except:
                return None
        return None

    def _update_fetch_log_time(self):
        try:
            log = {}
            if os.path.exists(self.fetch_log_file):
                try:
                     with open(self.fetch_log_file, 'r') as f:
                        log = json.load(f)
                except:
                    pass
            
            log['last_market_sentiment_fetch'] = datetime.datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
            
            with open(self.fetch_log_file, 'w') as f:
                json.dump(log, f)
        except Exception as e:
            print(f"Failed to update market fetch log: {e}")

    def load_cache(self):
        if os.path.exists(self.cache_file):
            try:
                df = pd.read_csv(self.cache_file)
                df['date'] = pd.to_datetime(df['date'])
                return df.set_index('date').sort_index()
            except Exception as e:
                print(f"Cache load failed: {e}")
        return None

    def save_cache(self, df):
        try:
            df.to_csv(self.cache_file)
        except Exception as e:
            print(f"Cache save failed: {e}")

    def fetch_sina_live(self, code):
        """
        获取新浪实时交易数据，主要用于补全当天的成交额
        code: sh000001, sz399001
        """
        url = f"http://hq.sinajs.cn/list={code}"
        headers = {"Referer": "https://finance.sina.com.cn/"}
        try:
            r = requests.get(url, headers=headers, timeout=5)
            if r.status_code == 200:
                text = r.text
                if code in text and '"' in text:
                    content = text.split('"')[1]
                    parts = content.split(',')
                    if len(parts) > 30:
                        date_str = parts[30]
                        # time_str = parts[31]
                        # Index 9 is amount in Yuan
                        amt = float(parts[9])
                        
                        df = pd.DataFrame({'date': [date_str], 'amount': [amt]})
                        df['date'] = pd.to_datetime(df['date'])
                        return df.set_index('date')['amount']
        except Exception as e:
            print(f"Fetch Sina Live failed for {code}: {e}")
        return None

    def get_sh_sz_turnover(self, beg="0"):
        """
        获取沪深两市成交额
        返回: pd.Series (index=Date, value=Amount in Trillions)
        """
        # 上证指数 1.000001
        # 深证成指 0.399001
        
        # 东方财富 K线接口
        # f51: 日期, f57: 成交额
        # 尝试多个备用域名
        self.kline_urls = [
            "https://push2his.eastmoney.com/api/qt/stock/kline/get",
            "http://push2his.eastmoney.com/api/qt/stock/kline/get",
            "https://push2.eastmoney.com/api/qt/stock/kline/get"
        ]
        
        def fetch_one(secid):
            params = {
                "secid": secid,
                "fields1": "f1",
                "fields2": "f51,f57",
                "klt": "101", # 日线
                "fqt": "1",
                "beg": beg,
                "end": "20500000",
                "lmt": "800", # 最近800天
                "ut": "fa5fd1943c7b386f172d6893dbfba10b",
            }
            headers = self.headers.copy()
            headers.update({
                "Referer": "https://quote.eastmoney.com/",
                "Accept": "*/*",
            })
            
            for url in self.kline_urls:
                try:
                    # verify=False 避免 SSL 握手失败
                    r = requests.get(url, params=params, headers=headers, timeout=5, verify=False)
                    if r.status_code != 200:
                        continue
                        
                    data = r.json()
                    if data and data['data'] and data['data']['klines']:
                        klines = data['data']['klines']
                        rows = []
                        for line in klines:
                            dt_str, amt_str = line.split(',')
                            rows.append({'date': dt_str, 'amount': float(amt_str)})
                        df = pd.DataFrame(rows)
                        df['date'] = pd.to_datetime(df['date'])
                        return df.set_index('date')['amount']
                except Exception as e:
                    print(f"Error fetching {url} for {secid}: {e}")
            
            print(f"All URLs failed for {secid}")
            
            # --- Fallback to Sohu (Has Amount!) ---
            try:
                # Sohu code: SH="zs_000001", SZ="zs_399106" (Composite, not Component which is smaller)
                sohu_code = "zs_000001" if secid == "1.000001" else "zs_399106"
                
                # Sohu uses YYYYMMDD for start/end
                today_str = datetime.datetime.now(ZoneInfo('Asia/Shanghai')).strftime("%Y%m%d")
                start_str = "20230101" 
                if beg and beg != "0":
                    start_str = beg
                
                url_sohu = "http://q.stock.sohu.com/hisHq"
                params_sohu = {
                    "code": sohu_code,
                    "start": start_str,
                    "end": today_str,
                    "stat": "1",
                    "order": "D",
                    "period": "d"
                }
                print(f"Trying Sohu fallback for {sohu_code}...")
                r = requests.get(url_sohu, params=params_sohu, headers=self.headers, timeout=5)
                # Response: [{"hq": [[date, open, close, ..., vol, amt(wan), ...]], "code":...}]
                data = r.json()
                
                if isinstance(data, list) and len(data) > 0 and 'hq' in data[0]:
                    hq = data[0]['hq']
                    rows = []
                    for item in hq:
                        # item format: [date, open, close, change, ratio, low, high, vol, amt, ...]
                        if len(item) < 9: continue
                        dt_str = item[0]
                        amt_wan = float(item[8])
                        # Wan Yuan to Yuan: * 10000
                        amt = amt_wan * 10000
                        rows.append({'date': dt_str, 'amount': amt})
                    
                    if rows:
                        df = pd.DataFrame(rows)
                        df['date'] = pd.to_datetime(df['date'])
                        print(f"Sohu fallback success for {sohu_code}")
                        
                        # Check if we need to append today's data from Sina Live
                        # Sohu usually updates after close, but sometimes delays.
                        # Always try to fetch live data for today if Sohu doesn't have it (or even if it does, live might be fresher)
                        
                        try:
                            # Map secid to sina code
                            sina_live_code = "sh000001" if secid == "1.000001" else "sz399001"
                            live_df = self.fetch_sina_live(sina_live_code)
                            
                            if live_df is not None and not live_df.empty:
                                live_date = live_df.index[0]
                                if live_date not in df['date'].values:
                                    print(f"Appending Sina Live data for {sina_live_code}: {live_date.date()}")
                                    # live_df index is date, value is amount. Reset to match df format
                                    live_row = pd.DataFrame({'date': [live_date], 'amount': [live_df.iloc[0]]})
                                    df = pd.concat([df, live_row], ignore_index=True)
                                else:
                                    # Update today's data if exists (realtime is better than hisHq history if same day)
                                    print(f"Updating today's data from Sina Live for {sina_live_code}")
                                    df.loc[df['date'] == live_date, 'amount'] = live_df.iloc[0]
                        except Exception as e_live:
                            print(f"Error fetching live data: {e_live}")

                        return df.set_index('date')['amount']
            except Exception as e:
                 print(f"Sohu fallback failed for {secid}: {e}")

            # --- Fallback to Sina (Volume -> Estimated Turnover) ---
            # Try Sina Live FIRST if historical Sina fails or as a supplement?
            # If Sohu failed, we have NO historical data. 
            # We can at least return Today's data from Sina Live to keep the app running for today.
            
            sina_symbol = "sh000001" if secid == "1.000001" else "sz399001"
            
            # 1. Try Sina Live for at least TODAY's data
            live_df = self.fetch_sina_live(sina_symbol)
            if live_df is not None:
                print(f"Sina Live success for {sina_symbol} (Single Day)")
                # If we only have today, that's better than nothing.
                # But if user requested historical (datalen=800), we still lack history.
                # We can try to fetch history from Sina KLine (estimated) and overwrite today with Live.
            
            try:
                # Sina symbol: SH="sh000001", SZ="sz399001"
                url_sina = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
                params_sina = {
                    "symbol": sina_symbol,
                    "scale": "240",
                    "ma": "no",
                    "datalen": "800"
                }
                print(f"Trying Sina fallback for {sina_symbol}...")
                r = requests.get(url_sina, params=params_sina, headers=self.headers, timeout=5)
                data = r.json()
                if isinstance(data, list) and len(data) > 0:
                     rows = []
                     for item in data:
                         # item: {'day': '2024-01-01', 'volume': '123456'}
                         # Approx: Turnover = Volume(Shares) * 12.0 (Avg Price)
                         vol = float(item['volume'])
                         amt = vol * 12.0
                         rows.append({'date': item['day'], 'amount': amt})
                     
                     df = pd.DataFrame(rows)
                     df['date'] = pd.to_datetime(df['date'])
                     print(f"Sina fallback success for {sina_symbol}")
                     
                     # MERGE LIVE DATA
                     if live_df is not None:
                         live_date = live_df.index[0]
                         mask = df['date'] == live_date
                         if mask.any():
                             df.loc[mask, 'amount'] = live_df.iloc[0]
                             print(f"Overwrote Sina estimated data with Live data for {live_date.date()}")
                         else:
                             live_row = pd.DataFrame({'date': [live_date], 'amount': [live_df.iloc[0]]})
                             df = pd.concat([df, live_row], ignore_index=True)
                     
                     return df.set_index('date')['amount']
            except Exception as e:
                print(f"Sina fallback failed: {e}")

            if live_df is not None:
                 print(f"Returning Sina Live data only for {sina_symbol}")
                 return live_df

            return None
            return None

        sh = fetch_one("1.000001")
        sz = fetch_one("0.399001")
        
        if sh is not None and sz is not None:
            # align
            total = sh + sz
            # 数据清洗，去除NaN
            total = total.dropna()
            # 转换为万亿 (原始单位通常是 元? 还是 万? 还是 亿?)
            # 东财 f57 通常是元。
            # 上证日成交3000亿 = 3*10^11. 万亿 = 10^12. -> 0.3
            return total / 1e12
        else:
            return None

    def get_margin_buy(self):
        """
        获取全市场融资买入额，返回单位为元的 Series。
        """
        url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
        cutoff_date = (
            pd.Timestamp.now(tz='Asia/Shanghai') - pd.Timedelta(days=365*3)
        ).date().isoformat()
        params = {
            "reportName": "RPTA_WEB_MARGIN_DAILYTRADE",
            "columns": "STATISTICS_DATE,FIN_BUY_AMT",
            "pageNumber": "1",
            "pageSize": "500",
            "sortColumns": "STATISTICS_DATE",
            "sortTypes": "-1",
            "filter": f"(STATISTICS_DATE>='{cutoff_date}')",
        }

        records = []
        try:
            for page in range(1, 11):
                params["pageNumber"] = str(page)
                response = requests.get(url, params=params, headers=self.headers, timeout=10)
                response.raise_for_status()
                payload = response.json()
                if not payload.get("success") or not payload.get("result"):
                    raise ValueError(payload.get("message") or "Invalid margin data response")

                result = payload["result"]
                rows = result.get("data") or []
                if not rows:
                    break
                records.extend(rows)

                if page >= int(result.get("pages") or 1):
                    break
        except Exception as e:
            print(f"Error fetching margin data: {e}")
            return None

        if not records:
            return None

        df = pd.DataFrame(records)
        df["date"] = pd.to_datetime(df["STATISTICS_DATE"])
        # 东方财富该接口的融资买入额单位为亿元。
        df["margin_buy"] = pd.to_numeric(df["FIN_BUY_AMT"], errors="coerce") * 1e8
        total = df.set_index("date")["margin_buy"].sort_index()
        return total[total.index >= pd.Timestamp(cutoff_date)]

    def get_temperature_data(self, force_refresh=False):
        # 1. Loading Cache
        cache = self.load_cache()
        today = datetime.datetime.now(ZoneInfo('Asia/Shanghai')).date()
        
        latest_date = None
        need_fetch = True
        
        if cache is not None and not cache.empty:
            # 连续移除已经过期且仍标记为预估的尾部数据，待接口补齐后用实际值替换。
            if 'is_simulated' in cache.columns:
                try:
                    removed = False
                    while not cache.empty:
                        is_sim = str(cache.iloc[-1]['is_simulated']).lower() in ('true', '1')
                        last_dt = cache.index[-1].date()
                        if not is_sim or last_dt >= today:
                            break
                        print(f"Removing simulated data from {last_dt} to fetch actual data.")
                        cache = cache.iloc[:-1]
                        removed = True
                    if removed:
                        self.save_cache(cache)
                except Exception as e:
                    print(f"Error checking simulated status: {e}")

            if not cache.empty:
                latest_date = cache.index[-1].date()
            else:
                latest_date = None

            # If we have data for today (or future), skip fetch
            if latest_date and latest_date >= today:
                if force_refresh:
                    print(f"Force refresh requested. Deleting today's data from cache.")
                    # 显式从缓存中删除今天及以后的数据，确保重新获取时能够覆盖
                    cache = cache[cache.index.date < today]
                    # 立即保存清理后的缓存到文件，确保文件状态同步
                    self.save_cache(cache)
                    
                    if not cache.empty:
                        latest_date = cache.index[-1].date()
                    else:
                        latest_date = None
                    # 强制需要fetch
                    need_fetch = True
                else:
                    print(f"Cache up to date ({latest_date}), skipping API fetch.")
                    need_fetch = False
            else:
                # Latest date is OLDER than today.
                # However, we should also check if we recently tried fetching (Fetch Throttling)
                last_fetch_str = self._get_fetch_log_time()
                current_time = datetime.datetime.now(ZoneInfo('Asia/Shanghai'))
                checkpoint_morning = current_time.replace(hour=9, minute=10, second=0, microsecond=0)
                checkpoint_midday = current_time.replace(hour=11, minute=30, second=0, microsecond=0)
                checkpoint_close = current_time.replace(hour=15, minute=30, second=0, microsecond=0)
                
                # Default: Fetch if we haven't fetched at all
                # If force_refresh is True, always fetch
                need_fetch = True if force_refresh else True
                
                if last_fetch_str and not force_refresh:
                    try:
                        last_fetch = datetime.datetime.strptime(last_fetch_str, '%Y-%m-%d %H:%M:%S').replace(tzinfo=ZoneInfo('Asia/Shanghai'))
                        
                        # Logic:
                        # If last fetch was TODAY
                        if last_fetch.date() == current_time.date():
                            
                            target_time = None
                            if current_time > checkpoint_close:
                                target_time = checkpoint_close
                            elif current_time > checkpoint_morning: # Covers trading day
                                target_time = checkpoint_morning
                            
                            # If we fetched AFTER the latest target time, we are good.
                            # Exception: If we are in trading hours (9:30 - 15:00), maybe we want more frequent updates?
                            # User said: "Unless ... 9:10am ... 3:30pm" implies ONLY those times or new day.
                            # So even if trading, we don't spam fetch unless we hit those marks?
                            # Actually, "新的一天打开" implies first open today.
                            
                            # Let's simplify:
                            # If we have fetched today...
                            
                            # Case 1: Before 9:10
                            if current_time < checkpoint_morning:
                                # Data unlikely to change from yesterday close, wait.
                                if last_fetch >= current_time.replace(hour=0, minute=0):
                                    need_fetch = False
                                    
                            # Case 2: After 9:10 but before 15:30
                            elif current_time < checkpoint_close:
                                # We want at least one fetch after 9:10
                                if last_fetch >= checkpoint_morning:
                                    need_fetch = False
                                    
                            # Case 3: After 15:30
                            else:
                                # We want at least one fetch after 15:30
                                if last_fetch >= checkpoint_close:
                                    need_fetch = False
                        
                        else:
                            # Last fetch was NOT today -> Must fetch
                            need_fetch = True
                            
                    except Exception as e:
                        print(f"Date parse error in strategies, defaulting to fetch: {e}")
                        need_fetch = True
                
                if not need_fetch:
                     print(f"Skipping market data fetch. Last attempt ({last_fetch_str}) is sufficient for now.")

        
        # 2. Fetch New Data if needed
        if need_fetch:
            print("Fetching new market data...")
            self._update_fetch_log_time()
            
            start_date_str = "0"
            if latest_date:
                # Fetch from next day
                start_date_str = (latest_date + datetime.timedelta(days=1)).strftime("%Y%m%d")
            
            turnover = self.get_sh_sz_turnover(beg=start_date_str)
            # Current margin API fetches all, we will filter later
            margin_buy = self.get_margin_buy()
            
            self.is_simulated = False
            
            if turnover is None:
                print("Turnover fetch failed.")
            
            # Combine new data
            if turnover is not None and margin_buy is not None:
                try:
                    df_new = pd.DataFrame({'turnover_trillion': turnover, 'margin_buy': margin_buy})
                    df_new['is_simulated'] = False # Default Flag

                    # Filter only new data
                    if latest_date:
                        df_new = df_new[df_new.index.date > latest_date]
                    
                    # 成交额可能已更新，但两融接口会延迟数日；逐日补算已完成的交易日，
                    # 避免因为今天尚无两融数据而丢弃此前所有有效记录。
                    if not df_new.empty:
                        utc_now = datetime.datetime.now(datetime.timezone.utc)
                        cst_now = utc_now + datetime.timedelta(hours=8)

                        # 获取最近一条有效的融资占比，避免 NaN 被传播到估算结果。
                        previous_rows = df_new.iloc[::-1].to_dict('records')
                        if cache is not None and not cache.empty:
                            previous_rows.extend(cache.iloc[::-1].to_dict('records'))

                        prev_ratio = 8.5
                        for previous_row in previous_rows:
                            try:
                                p_to = float(previous_row['turnover_trillion'])
                                p_mb = float(previous_row['margin_buy'])
                                if (
                                    pd.notna(p_to) and pd.notna(p_mb)
                                    and p_to > 0 and p_mb >= 0
                                    and math.isfinite(p_to) and math.isfinite(p_mb)
                                ):
                                    prev_ratio = (p_mb / (p_to * 1e12)) * 100
                                    break
                            except (KeyError, TypeError, ValueError):
                                continue

                        for idx, row in df_new.iterrows():
                            if pd.notna(row['margin_buy']) or pd.isna(row['turnover_trillion']):
                                continue
                            if idx.date() > cst_now.date():
                                continue
                            if idx.date() == cst_now.date() and cst_now.hour < 15:
                                continue

                            est_margin_buy = (prev_ratio / 100) * row['turnover_trillion'] * 1e12
                            df_new.at[idx, 'margin_buy'] = est_margin_buy
                            df_new.at[idx, 'is_simulated'] = True
                            self.is_simulated = True
                            print(f"Estimated margin buy for {idx.date()} using ratio {prev_ratio:.2f}%: {est_margin_buy/1e8:.2f} 亿")

                    # Drop NaN if margin buy is still missing for non-estimated rows
                    df_new = df_new.dropna(subset=['turnover_trillion', 'margin_buy'])
                    
                    if not df_new.empty:
                        print(f"Got {len(df_new)} new records.")
                        if cache is not None:
                            df_final = pd.concat([cache, df_new])
                            # Remove duplicates
                            df_final = df_final[~df_final.index.duplicated(keep='last')]
                            df_final = df_final.sort_index()
                            cache = df_final
                        else:
                            cache = df_new
                        
                        # Update cache file
                        self.save_cache(cache)
                    else:
                        print("No new data to append.")
                except Exception as e:
                    print(f"Error merging new data: {e}")

        # 3. Use Cache for Calculation
        if cache is None or cache.empty:
            print("No data available. Simulation is disabled.")
            self.is_simulated = False
            return None
        
        df = cache.copy()
        
        try:
            # 融资占比% = (融资买入额 / 成交额) * 100
            turnover_yuan = df['turnover_trillion'] * 1e12
            df['margin_ratio_pct'] = (df['margin_buy'] / turnover_yuan) * 100
            
            # --- 恢复原公式 ---
            # 温度 = [(融资占比% - 4.5) × 7.5] + [(成交额万亿 - 0.65) × 17]
            
            base_score = (df['margin_ratio_pct'] - 4.5) * 7.5
            correction_score = (df['turnover_trillion'] - 0.65) * 17
            
            df['temperature'] = base_score + correction_score
            df = df.dropna(subset=['temperature'])

            # Restore simulation flag from cache if available
            if 'is_simulated' in df.columns and not df.empty:
                last_row_simulated = df.iloc[-1]['is_simulated']
                # Check for boolean True or string 'True' or 1
                if str(last_row_simulated).lower() in ('true', '1'):
                    self.is_simulated = True
                else:
                    self.is_simulated = False
            elif not hasattr(self, 'is_simulated'):
                self.is_simulated = False

            return df
        except Exception as e:
            print(f"Error calculating temperature: {e}")
            return None

if __name__ == "__main__":
    ms = MarketSentiment()
    df = ms.get_temperature_data()
    if df is not None:
        print(df.tail())
    else:
        print("Failed to compute temperature.")
