#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
澳彩生肖预测 - WebApp 后端
Flask + APScheduler，每天 11:00 自动更新数据
"""

import json
import ssl
import urllib.request
import os
import sys
from datetime import datetime, timedelta
from collections import Counter, OrderedDict
import threading
import time

from flask import Flask, render_template, jsonify, request, Response

# ── PyInstaller 打包兼容 ──
def resource_path(relative_path):
    """获取资源文件路径，兼容 PyInstaller 打包和开发环境"""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.abspath(os.path.dirname(__file__))
    return os.path.join(base, relative_path)

template_dir = resource_path('templates')
app = Flask(__name__, template_folder=template_dir)
app.config['TEMPLATES_AUTO_RELOAD'] = True

# ═══════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════
ZODIAC_NAMES = ['鼠', '牛', '虎', '兔', '龍', '蛇', '馬', '羊', '猴', '雞', '狗', '豬']
ALL_ZODIACS = list(ZODIAC_NAMES)
WINDOW_SIZE = 30
CURRENT_YEAR = datetime.now().year

# 全局缓存
_cache = {
    'data': None,
    'last_update': None,
    'next_update': None,
    'updating': False,
}
_cache_lock = threading.Lock()


# ═══════════════════════════════════════════════
# 生肖工具函数
# ═══════════════════════════════════════════════
def get_lunar_zodiac_index(year=None):
    if year is None:
        year = datetime.now().year
    return (year - 4) % 12


def get_lunar_zodiac_name(year=None):
    return ZODIAC_NAMES[get_lunar_zodiac_index(year)]


def get_lunar_zodiac_map(year=None):
    if year is None:
        year = datetime.now().year
    year_idx = get_lunar_zodiac_index(year)
    zodiac_map = {z: [] for z in ZODIAC_NAMES}
    for n in range(1, 50):
        zodiac_idx = (year_idx - (n - 1)) % 12
        zodiac = ZODIAC_NAMES[zodiac_idx]
        zodiac_map[zodiac].append(n)
    return zodiac_map


CURRENT_LUNAR_ZODIAC = get_lunar_zodiac_name(CURRENT_YEAR)
ZODIAC_NUMBER_MAP = get_lunar_zodiac_map(CURRENT_YEAR)

# 生肖emoji
ZODIAC_EMOJI = {
    '鼠': '🐭', '牛': '🐮', '虎': '🐯', '兔': '🐰',
    '龍': '🐉', '蛇': '🐍', '馬': '🐴', '羊': '🐑',
    '猴': '🐵', '雞': '🐔', '狗': '🐶', '豬': '🐷',
}


def get_zodiac_by_number(n, year=None):
    if year is None:
        year = datetime.now().year
    year_idx = (year - 4) % 12
    zodiac_idx = (year_idx - (n - 1)) % 12
    if 0 <= zodiac_idx < 12:
        return ZODIAC_NAMES[zodiac_idx]
    return None


# ═══════════════════════════════════════════════
# 数据获取
# ═══════════════════════════════════════════════
def fetch_recent_data(count=100):
    all_records = []
    for year in [datetime.now().year, datetime.now().year - 1]:
        url = f'https://history.macaumarksix.com/history/macaujc2/y/{year}'
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Referer': 'https://www.macaumarksix.com/',
        }
        req = urllib.request.Request(url, headers=headers)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(req, timeout=15, context=ctx) as response:
                text = response.read().decode('utf-8', errors='ignore')
                data = json.loads(text)
                records = data if isinstance(data, list) else data.get('data', [])
                all_records.extend(records)
        except Exception as e:
            print(f'[FETCH] 获取{year}年数据失败: {e}')

    seen = set()
    unique = []
    for r in all_records:
        exp = r.get('expect', '')
        if exp and exp not in seen:
            seen.add(exp)
            unique.append(r)
    unique.sort(key=lambda x: x.get('expect', ''))
    return unique[-count:]


def fetch_latest_draw():
    """获取最新一期开奖结果"""
    url = 'https://macaumarksix.com/api/live2'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Referer': 'https://www.macaumarksix.com/',
    }
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as response:
            text = response.read().decode('utf-8', errors='ignore')
            data = json.loads(text)
            if isinstance(data, list) and data:
                return data[0]
            return data
    except Exception as e:
        print(f'[LATEST] 获取最新开奖失败: {e}')
        return None


def extract_zodiacs(record):
    zodiacs = []
    opencode = record.get('opencode', '')
    if opencode:
        for part in opencode.split(','):
            if ';' in part:
                zodiacs.extend(part.split(';'))
    if not zodiacs:
        zodiac = record.get('zodiac', '')
        if zodiac:
            zodiacs = zodiac.split(',')
    return [z.strip() for z in zodiacs if z.strip()]


def get_special_zodiac(record):
    zodiacs = extract_zodiacs(record)
    return zodiacs[-1] if zodiacs else None


def get_special_number(record):
    opencode = record.get('openCode') or record.get('opencode', '')
    if opencode:
        parts = [p.strip() for p in str(opencode).split(',') if p.strip()]
        if parts:
            try:
                return int(parts[-1])
            except ValueError:
                pass
    return None


def get_special_tail(record):
    num = get_special_number(record)
    if num is not None:
        return num % 10
    return None


# ═══════════════════════════════════════════════
# 动态杀尾
# ═══════════════════════════════════════════════
def dynamic_kill_tails(records, kill_n=3, top_n=7):
    all_tails = list(range(10))
    total = len(records)

    tail_counter = Counter()
    for r in records:
        t = get_special_tail(r)
        if t is not None:
            tail_counter[t] += 1
    for t in all_tails:
        if t not in tail_counter:
            tail_counter[t] = 0
    tail_freq = dict(sorted(tail_counter.items()))

    recent_10 = records[-10:] if total >= 10 else records
    recent_30 = records[-30:] if total >= 30 else records

    freq_10 = Counter()
    freq_30 = Counter()
    for r in recent_10:
        t = get_special_tail(r)
        if t is not None:
            freq_10[t] += 1
    for r in recent_30:
        t = get_special_tail(r)
        if t is not None:
            freq_30[t] += 1

    change_rate = {}
    for t in all_tails:
        f10 = freq_10.get(t, 0) / max(len(recent_10), 1)
        f30 = freq_30.get(t, 0) / max(len(recent_30), 1)
        if f30 > 0:
            change_rate[t] = (f10 - f30) / f30
        else:
            change_rate[t] = 999.0 if freq_10.get(t, 0) > 0 else 0.0

    sorted_by_change = sorted(change_rate.items(), key=lambda x: abs(x[1]), reverse=True)
    killed_tails = [t for t, _ in sorted_by_change[:kill_n]]
    recommended = [t for t in all_tails if t not in killed_tails]

    if len(recommended) < top_n:
        sorted_all = sorted(tail_counter.items(), key=lambda x: x[1], reverse=True)
        for t, _ in sorted_all:
            if t not in recommended:
                recommended.append(t)
            if len(recommended) >= top_n:
                break

    recommended = sorted(recommended[:top_n])

    window_size = 30
    validation_details = []
    if len(records) < window_size + 1:
        return recommended, tail_freq, 0.0, killed_tails, validation_details

    hit_count = 0
    total_count = 0
    for i in range(window_size, len(records)):
        window = records[i - window_size:i]
        actual_tail = get_special_tail(records[i])
        if actual_tail is None:
            continue
        rec, _, _, _, _ = dynamic_kill_tails(window, kill_n=kill_n, top_n=top_n)
        hit = actual_tail in rec
        hit_count += int(hit)
        total_count += 1
        validation_details.append({
            'period': records[i].get('expect', ''),
            'actual_tail': actual_tail,
            'predicted_tails': sorted(rec),
            'hit': hit,
        })

    hit_rate = hit_count / total_count * 100 if total_count > 0 else 0.0
    return recommended, tail_freq, round(hit_rate, 1), killed_tails, validation_details[-10:]


# ═══════════════════════════════════════════════
# 8种预测方法
# ═══════════════════════════════════════════════
def method_hot(records, top_n=3):
    counter = Counter()
    for r in records:
        for z in extract_zodiacs(r):
            counter[z] += 1
    return [z for z, _ in counter.most_common(top_n)]


def method_cold(records, top_n=3):
    counter = Counter()
    for r in records:
        for z in extract_zodiacs(r):
            counter[z] += 1
    for z in ALL_ZODIACS:
        if z not in counter:
            counter[z] = 0
    return [z for z, _ in sorted(counter.items(), key=lambda x: x[1])[:top_n]]


def method_momentum(records, top_n=3):
    recent = records[-5:] if len(records) >= 5 else records
    counter = Counter()
    for r in recent:
        for z in extract_zodiacs(r):
            counter[z] += 1
    return [z for z, _ in counter.most_common(top_n)]


def method_trend(records, top_n=3):
    half = len(records) // 2
    first_half = records[:half]
    second_half = records[half:]
    counter1 = Counter()
    counter2 = Counter()
    for r in first_half:
        for z in extract_zodiacs(r):
            counter1[z] += 1
    for r in second_half:
        for z in extract_zodiacs(r):
            counter2[z] += 1
    growth = {}
    for z in ALL_ZODIACS:
        c1 = counter1.get(z, 0)
        c2 = counter2.get(z, 0)
        if c1 == 0:
            growth[z] = c2 + 0.5
        else:
            growth[z] = (c2 - c1) / c1 + c2 * 0.3
    sorted_growth = sorted(growth.items(), key=lambda x: x[1], reverse=True)
    return [z for z, _ in sorted_growth[:top_n]]


def method_missing(records, top_n=3):
    miss_count = {}
    for z in ALL_ZODIACS:
        miss = 0
        for r in reversed(records):
            if z in extract_zodiacs(r):
                break
            miss += 1
        miss_count[z] = miss
    sorted_miss = sorted(miss_count.items(), key=lambda x: x[1], reverse=True)
    return [z for z, _ in sorted_miss[:top_n]]


def method_bayes(records, top_n=3):
    prior = {z: 1 for z in ALL_ZODIACS}
    for r in records:
        for z in extract_zodiacs(r):
            prior[z] += 1
    recent10 = records[-10:] if len(records) >= 10 else records
    recent5 = records[-5:] if len(records) >= 5 else records
    likelihood = {z: 0 for z in ALL_ZODIACS}
    for r in recent10:
        for z in extract_zodiacs(r):
            likelihood[z] += 1
    for r in recent5:
        for z in extract_zodiacs(r):
            likelihood[z] += 2
    posterior = {}
    for z in ALL_ZODIACS:
        posterior[z] = prior[z] * (1 + likelihood[z])
    sorted_p = sorted(posterior.items(), key=lambda x: x[1], reverse=True)
    return [z for z, _ in sorted_p[:top_n]]


def method_neighbor_tail(records, top_n=3):
    if len(records) < 10:
        return method_hot(records, top_n=3)
    tail_zodiac_pairs = []
    for i in range(1, min(len(records), 20)):
        prev_tail = get_special_tail(records[i-1])
        curr_zodiacs = extract_zodiacs(records[i])
        if prev_tail is not None and curr_zodiacs:
            tail_zodiac_pairs.append((prev_tail, curr_zodiacs))
    tail_follow = {t: Counter() for t in range(10)}
    for prev_tail, zodiacs in tail_zodiac_pairs:
        for z in zodiacs:
            tail_follow[prev_tail][z] += 1
    last_tail = get_special_tail(records[-1])
    if last_tail is None:
        return method_hot(records, top_n)
    neighbor_tails = sorted({last_tail, (last_tail + 1) % 10, (last_tail - 1) % 10})
    combined = Counter()
    for nt in neighbor_tails:
        for z, cnt in tail_follow[nt].most_common(5):
            combined[z] += cnt
    if sum(combined.values()) < 3:
        return method_hot(records, top_n)
    return [z for z, _ in combined.most_common(top_n)]


def method_double_check(records, top_n=3):
    zodiac_counter = Counter()
    for r in records:
        for z in extract_zodiacs(r):
            zodiac_counter[z] += 1
    hot_zodiacs = [z for z, _ in zodiac_counter.most_common(7)]
    tail_counter = Counter()
    for r in records:
        t = get_special_tail(r)
        if t is not None:
            tail_counter[t] += 1
    hot_tails = [t for t, _ in tail_counter.most_common(7)]
    zt_map = {z: set() for z in ALL_ZODIACS}
    for n in range(1, 50):
        z = get_zodiac_by_number(n)
        if z:
            t = n % 10
            if t in hot_tails:
                zt_map[z].add(t)
    score = {}
    for z in hot_zodiacs:
        tail_match = len(zt_map.get(z, set()))
        score[z] = zodiac_counter.get(z, 0) * (1 + tail_match)
    sorted_score = sorted(score.items(), key=lambda x: x[1], reverse=True)
    result = [z for z, _ in sorted_score[:top_n]]
    if len(result) < top_n:
        for z, _ in zodiac_counter.most_common(top_n + 3):
            if z not in result:
                result.append(z)
            if len(result) >= top_n:
                break
    return result


ALL_METHODS = {
    'HOT': method_hot,
    'COLD': method_cold,
    'MOMENTUM': method_momentum,
    'TREND': method_trend,
    'MISSING': method_missing,
    'BAYES': method_bayes,
    'NEIGHBOR_TAIL': method_neighbor_tail,
    'DOUBLE_CHECK': method_double_check,
}

METHOD_LABELS = {
    'HOT': '热号法',
    'COLD': '冷号法',
    'MOMENTUM': '动量法',
    'TREND': '趋势法',
    'MISSING': '遗漏法',
    'BAYES': '贝叶斯',
    'NEIGHBOR_TAIL': '邻尾法',
    'DOUBLE_CHECK': '双重验证',
}


# ═══════════════════════════════════════════════
# 滚动窗口验证
# ═══════════════════════════════════════════════
def rolling_window_validation(records, window_size=30):
    if len(records) < window_size + 1:
        return [], {}
    results = []
    method_stats = {name: {'main_hits': 0, 'any_hits': 0, 'total': 0,
                           'recent_main': [], 'recent_any': []}
                    for name in ALL_METHODS}
    for i in range(window_size, len(records)):
        window = records[i - window_size:i]
        actual_record = records[i]
        actual_zodiac = get_special_zodiac(actual_record)
        if not actual_zodiac:
            continue
        period = actual_record.get('expect', '')
        period_result = {
            'period': period,
            'actual_zodiac': actual_zodiac,
            'predictions': {},
            'main_hit': {},
            'any_hit': {},
        }
        for method_name, method_func in ALL_METHODS.items():
            try:
                predicted = method_func(window, top_n=3)
                main_hit = (actual_zodiac == predicted[0]) if predicted else False
                any_hit = (actual_zodiac in predicted) if predicted else False
                period_result['predictions'][method_name] = predicted
                period_result['main_hit'][method_name] = main_hit
                period_result['any_hit'][method_name] = any_hit
                method_stats[method_name]['total'] += 1
                if main_hit:
                    method_stats[method_name]['main_hits'] += 1
                if any_hit:
                    method_stats[method_name]['any_hits'] += 1
                method_stats[method_name]['recent_main'].append(1 if main_hit else 0)
                method_stats[method_name]['recent_any'].append(1 if any_hit else 0)
                if len(method_stats[method_name]['recent_main']) > 20:
                    method_stats[method_name]['recent_main'] = method_stats[method_name]['recent_main'][-20:]
                    method_stats[method_name]['recent_any'] = method_stats[method_name]['recent_any'][-20:]
            except Exception:
                pass
        results.append(period_result)
    for name in method_stats:
        stats = method_stats[name]
        total = stats['total']
        stats['main_rate'] = round(stats['main_hits'] / total * 100, 1) if total > 0 else 0
        stats['any_rate'] = round(stats['any_hits'] / total * 100, 1) if total > 0 else 0
        recent_main = stats['recent_main']
        recent_any = stats['recent_any']
        stats['recent_main_rate'] = round(sum(recent_main) / len(recent_main) * 100, 1) if recent_main else 0
        stats['recent_any_rate'] = round(sum(recent_any) / len(recent_any) * 100, 1) if recent_any else 0
    return results, method_stats


def get_best_method(method_stats, metric='recent_any_rate'):
    best_name = None
    best_rate = -1
    for name, stats in method_stats.items():
        rate = stats.get(metric, 0)
        if rate > best_rate:
            best_rate = rate
            best_name = name
    return best_name, best_rate


def adaptive_predict(records, method_stats, window_size=30):
    window = records[-window_size:] if len(records) >= window_size else records
    method_predictions = {}
    for name, func in ALL_METHODS.items():
        try:
            method_predictions[name] = func(window, top_n=3)
        except Exception:
            method_predictions[name] = []
    weights = {}
    for name in method_stats:
        recent = method_stats[name].get('recent_any_rate', 0)
        overall = method_stats[name].get('any_rate', 0)
        weights[name] = recent * 0.7 + overall * 0.3 + 1
    zodiac_votes = Counter()
    for name, preds in method_predictions.items():
        w = weights.get(name, 1)
        for rank, zodiac in enumerate(preds[:3]):
            rank_weight = [3, 2, 1][rank] if rank < 3 else 1
            zodiac_votes[zodiac] += w * rank_weight
    top_3 = [z for z, _ in zodiac_votes.most_common(3)]
    while len(top_3) < 3:
        for z in ALL_ZODIACS:
            if z not in top_3:
                top_3.append(z)
                break
    return top_3, method_predictions, weights


def predict_pinteyixiao(records, method_stats, method_predictions, weights, window_size=30):
    method_top1 = {}
    for name, preds in method_predictions.items():
        method_top1[name] = preds[0] if preds else None
    zodiac_score = Counter()
    score_detail = {}
    for name, zodiac in method_top1.items():
        if zodiac is None:
            continue
        w = weights.get(name, 1)
        zodiac_score[zodiac] += w
        if zodiac not in score_detail:
            score_detail[zodiac] = []
        score_detail[zodiac].append(f"{name}({w:.1f})")
    if zodiac_score:
        best_zodiac = zodiac_score.most_common(1)[0][0]
    else:
        best_zodiac = ALL_ZODIACS[0]
    return best_zodiac, method_top1, score_detail


def analyze_zodiac_frequency(records):
    zodiac_count = {}
    for record in records:
        for zodiac in extract_zodiacs(record):
            zodiac_count[zodiac] = zodiac_count.get(zodiac, 0) + 1
    sorted_zodiacs = sorted(zodiac_count.items(), key=lambda x: x[1], reverse=True)
    return sorted_zodiacs, zodiac_count


# ═══════════════════════════════════════════════
# 核心预测 - 返回结构化 JSON
# ═══════════════════════════════════════════════
def run_prediction():
    """执行完整预测，返回结构化字典"""
    records = fetch_recent_data(100)
    if not records or len(records) < 31:
        return {'error': '数据不足，无法预测', 'data_count': len(records)}

    rolling_results, method_stats = rolling_window_validation(records, WINDOW_SIZE)
    best_method, best_rate = get_best_method(method_stats, 'recent_any_rate')
    pred_zodiacs, method_predictions, weights = adaptive_predict(records, method_stats, WINDOW_SIZE)
    pinteyixiao, method_top1, score_detail = predict_pinteyixiao(
        records, method_stats, method_predictions, weights, WINDOW_SIZE)
    recommended_tails, tail_freq, tail_hit_rate, killed_tails, tail_validation = dynamic_kill_tails(records, kill_n=3, top_n=7)
    sorted_zodiacs, zodiac_count = analyze_zodiac_frequency(records)

    # 热尾号码（各方法推荐号码中命中热尾的，去重）
    hot_tail_set = set(recommended_tails)
    px_hot_nums = set()
    for name, z in method_top1.items():
        if z in ZODIAC_NUMBER_MAP:
            for n in ZODIAC_NUMBER_MAP[z]:
                if (n % 10) in hot_tail_set:
                    px_hot_nums.add(n)
    px_hot_sorted = sorted(px_hot_nums)

    # 各方法对应号码中命中热尾的详情
    method_hot_nums = {}
    for name, z in method_top1.items():
        if z and z in ZODIAC_NUMBER_MAP:
            all_nums = ZODIAC_NUMBER_MAP[z]
            hit_nums = [n for n in all_nums if (n % 10) in hot_tail_set]
            method_hot_nums[name] = {
                'zodiac': z,
                'zodiac_emoji': ZODIAC_EMOJI.get(z, ''),
                'all_nums': all_nums,
                'hit_nums': hit_nums,
            }

    # 下期期号
    latest_expect = records[-1].get('expect', '') if records else ''
    try:
        next_period = str(int(latest_expect) + 1)
    except Exception:
        next_period = '下一期'

    # 最终预测号码
    suggested = []
    for z in pred_zodiacs:
        if z in ZODIAC_NUMBER_MAP:
            suggested.extend(ZODIAC_NUMBER_MAP[z])

    # 最近10期
    recent_10 = []
    for r in records[-10:]:
        opencode = r.get('openCode') or r.get('opencode', '')
        special_num = get_special_number(r)
        special_zodiac = get_special_zodiac(r)
        recent_10.append({
            'period': r.get('expect', ''),
            'opencode': opencode,
            'special_num': special_num,
            'special_zodiac': special_zodiac,
            'special_zodiac_emoji': ZODIAC_EMOJI.get(special_zodiac, '') if special_zodiac else '',
            'special_tail': special_num % 10 if special_num is not None else None,
        })

    # 最近10期滚动验证（含各方法命中详情）
    recent_validation = []
    for r in rolling_results[-10:]:
        recent_validation.append({
            'period': r['period'],
            'actual_zodiac': r['actual_zodiac'],
            'main_hit': r['main_hit'],
            'any_hit': r['any_hit'],
        })

    # 平特一肖累计命中率趋势
    px_trend_labels = []
    px_trend_data = []
    cum_hits = 0
    cum_total = 0
    for r in rolling_results:
        cum_total += 1
        if r['main_hit'].get(best_method, False):
            cum_hits += 1
        px_trend_labels.append(str(r['period'])[-3:])
        px_trend_data.append(round(cum_hits / cum_total * 100, 1))

    # 组装结果
    result = {
        'update_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'year': CURRENT_YEAR,
        'lunar_zodiac': CURRENT_LUNAR_ZODIAC,
        'data_count': len(records),
        'earliest_period': records[0].get('expect', ''),
        'latest_period': latest_expect,
        'next_period': next_period,
        'validation_count': len(rolling_results),
        'method_stats': {},
        'best_method': best_method,
        'best_method_label': METHOD_LABELS.get(best_method, best_method),
        'best_rate': round(best_rate, 1),
        'method_predictions': {},
        'weights': {},
        'pred_zodiacs': pred_zodiacs,
        'pred_zodiacs_emoji': [ZODIAC_EMOJI.get(z, '') for z in pred_zodiacs],
        'pinteyixiao': pinteyixiao,
        'pinteyixiao_emoji': ZODIAC_EMOJI.get(pinteyixiao, ''),
        'pinteyixiao_nums': ZODIAC_NUMBER_MAP.get(pinteyixiao, []),
        'score_detail': score_detail,
        'recommended_tails': recommended_tails,
        'killed_tails': killed_tails,
        'tail_freq': tail_freq,
        'tail_hit_rate': tail_hit_rate,
        'tail_validation': list(reversed(tail_validation)),  # 最新在前
        'hot_nums': px_hot_sorted,
        'method_hot_nums': method_hot_nums,
        'suggested_nums': suggested,
        'zodiac_frequency': sorted_zodiacs[:12],
        'recent_10': list(reversed(recent_10)),  # 最新在前
        'recent_validation': list(reversed(recent_validation)),  # 最新在前
        'px_trend_labels': px_trend_labels,
        'px_trend_data': px_trend_data,
        'method_labels': METHOD_LABELS,
        'zodiac_emoji': ZODIAC_EMOJI,
        'zodiac_number_map': ZODIAC_NUMBER_MAP,
    }

    # 方法统计
    for name, stats in method_stats.items():
        result['method_stats'][name] = {
            'main_rate': stats['main_rate'],
            'any_rate': stats['any_rate'],
            'recent_main_rate': stats['recent_main_rate'],
            'recent_any_rate': stats['recent_any_rate'],
            'total': stats['total'],
            'label': METHOD_LABELS.get(name, name),
        }

    # 各方法预测
    for name, preds in method_predictions.items():
        result['method_predictions'][name] = preds
        result['weights'][name] = round(weights.get(name, 0), 2)

    return result


# ═══════════════════════════════════════════════
# 缓存管理
# ═══════════════════════════════════════════════
def update_prediction_cache():
    """更新预测缓存（在后台线程中运行）"""
    with _cache_lock:
        if _cache['updating']:
            print('[CACHE] 已有更新任务在运行，跳过')
            return
        _cache['updating'] = True

    print(f'[CACHE] 开始更新预测数据... {datetime.now()}')
    try:
        data = run_prediction()
        with _cache_lock:
            _cache['data'] = data
            _cache['last_update'] = datetime.now()
            # 下次更新时间：明天 11:00
            tomorrow = datetime.now() + timedelta(days=1)
            _cache['next_update'] = tomorrow.replace(hour=11, minute=0, second=0, microsecond=0)
            _cache['updating'] = False
        print(f'[CACHE] 更新完成！ {datetime.now()}')
    except Exception as e:
        print(f'[CACHE] 更新失败: {e}')
        with _cache_lock:
            _cache['updating'] = False


def get_next_update_time():
    """计算下次更新时间"""
    now = datetime.now()
    today_11 = now.replace(hour=11, minute=0, second=0, microsecond=0)
    if now < today_11:
        return today_11
    return (now + timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0)


# ═══════════════════════════════════════════════
# 路由
# ═══════════════════════════════════════════════
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/prediction')
def api_prediction():
    with _cache_lock:
        if _cache['data'] is None:
            return jsonify({'error': '数据加载中，请稍后刷新...'})

        data = _cache['data'].copy()
        data['last_update'] = _cache['last_update'].strftime('%Y-%m-%d %H:%M:%S') if _cache['last_update'] else None
        data['next_update'] = get_next_update_time().strftime('%Y-%m-%d %H:%M:%S')
        data['updating'] = _cache['updating']

    return jsonify(data)


@app.route('/api/refresh', methods=['POST'])
def api_refresh():
    """手动刷新"""
    thread = threading.Thread(target=update_prediction_cache, daemon=True)
    thread.start()
    return jsonify({'status': 'ok', 'message': '正在更新数据，请稍后刷新页面...'})


@app.route('/api/latest')
def api_latest():
    """获取最新一期开奖结果"""
    latest = fetch_latest_draw()
    if latest is None:
        return jsonify({'error': '获取最新开奖失败'})

    # 解析开奖号码和生肖
    opencode = latest.get('openCode') or latest.get('opencode', '')
    zodiac_str = latest.get('zodiac', '')
    wave_str = latest.get('wave', '')

    numbers = [p.strip() for p in opencode.split(',') if p.strip()]
    zodiacs = [z.strip() for z in zodiac_str.split(',') if z.strip()]
    waves = [w.strip() for w in wave_str.split(',') if w.strip()]

    # 特码（最后一个）
    special_num = None
    if numbers:
        try:
            special_num = int(numbers[-1])
        except ValueError:
            pass

    # 如果有新开奖（期号大于缓存的最新期号），触发后台更新
    latest_expect = latest.get('expect', '')
    with _cache_lock:
        cached_latest = _cache['data'].get('latest_period', '') if _cache['data'] else ''
    if latest_expect and cached_latest and latest_expect > cached_latest:
        print(f'[LATEST] 检测到新开奖 {latest_expect} > {cached_latest}，触发数据更新')
        thread = threading.Thread(target=update_prediction_cache, daemon=True)
        thread.start()

    result = {
        'expect': latest_expect,
        'openTime': latest.get('openTime', ''),
        'numbers': numbers,
        'zodiacs': zodiacs,
        'waves': waves,
        'special_num': special_num,
        'special_tail': special_num % 10 if special_num is not None else None,
        'special_zodiac': zodiacs[-1] if zodiacs else None,
        'special_zodiac_emoji': ZODIAC_EMOJI.get(zodiacs[-1], '') if zodiacs else '',
        'fetch_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    return jsonify(result)


@app.route('/api/live_proxy')
def live_proxy():
    """HLS 直播流代理（解决浏览器 CORS 限制，备用方案）"""
    url = 'https://live-macaujc.com/live/livestream/new.m3u8'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Referer': 'https://live-macaujc.com/',
    }
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    def generate():
        try:
            with urllib.request.urlopen(req, timeout=15, context=ctx) as response:
                while True:
                    chunk = response.read(4096)
                    if not chunk:
                        break
                    yield chunk
        except Exception as e:
            print(f'[LIVE_PROXY] 流代理错误: {e}')

    return Response(
        generate(),
        mimetype='application/vnd.apple.mpegurl',
        headers={
            'Cache-Control': 'no-cache, no-store, must-revalidate',
            'Pragma': 'no-cache',
            'Expires': '0',
            'Access-Control-Allow-Origin': '*',
        }
    )


# ═══════════════════════════════════════════════
# 定时任务（每天 11:00 自动更新）
# ═══════════════════════════════════════════════
def scheduled_update():
    """定时任务回调"""
    print(f'[SCHEDULE] 定时更新触发: {datetime.now()}')
    update_prediction_cache()


def start_scheduler():
    """启动 APScheduler 定时任务"""
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger

        scheduler = BackgroundScheduler()
        # 每天 11:00 执行
        scheduler.add_job(
            scheduled_update,
            CronTrigger(hour=11, minute=0),
            id='daily_update',
            name='每天11点更新预测数据',
            replace_existing=True,
        )
        scheduler.start()
        print('[SCHEDULER] 定时任务已启动：每天 11:00 自动更新')
        return scheduler
    except ImportError:
        print('[SCHEDULER] APScheduler 未安装，使用 threading 降级方案')
        # 降级：用线程定时检查
        def fallback_scheduler():
            while True:
                now = datetime.now()
                next_update = get_next_update_time()
                wait_seconds = (next_update - now).total_seconds()
                if wait_seconds > 0:
                    time.sleep(min(wait_seconds, 3600))  # 最多等1小时检查一次
                else:
                    update_prediction_cache()
                    time.sleep(60)
        thread = threading.Thread(target=fallback_scheduler, daemon=True)
        thread.start()
        return None


# ═══════════════════════════════════════════════
# 启动
# ═══════════════════════════════════════════════
def main():
    """主入口函数，兼容直接运行和 PyInstaller 打包，支持云部署"""
    # 启动时先加载一次数据
    print('[INIT] 正在加载预测数据...')
    update_prediction_cache()

    # 启动定时任务
    start_scheduler()

    # 延迟打开浏览器（仅本地运行时）
    if os.environ.get('RENDER') != 'true':
        def open_browser():
            import webbrowser
            time.sleep(2)
            webbrowser.open('http://localhost:5000')
        threading.Thread(target=open_browser, daemon=True).start()

    # 启动 Flask
    # Render 等云平台通过 PORT 环境变量指定端口
    port = int(os.environ.get('PORT', 5000))
    host = '0.0.0.0'
    print(f'[INIT] WebApp 启动: http://{host}:{port}')
    app.run(host=host, port=port, debug=False)

if __name__ == '__main__':
    main()
