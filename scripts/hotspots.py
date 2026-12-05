#!/usr/bin/env python3
"""Read public hotspot sources and leave editorial verification to the report."""

import argparse
import json
import re
import gzip
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from extra_sources import QQ_BOARDS, collect_extra
from video_categories import category_catalog


BEIJING = timezone(timedelta(hours=8))
CHART_URLS = (
    'https://xingyuan.beer/charts.json',
    'https://raw.githubusercontent.com/gezhongjian/xingyuan-charts-data/main/data/latest.json',
)
MUSIC_BOARDS = {
    'hot': ('douyin', 'music_hot', '抖音热歌榜'),
    'rise': ('douyin', 'music_rise', '抖音音乐飙升榜'),
}
SUPPORTING_MUSIC_BOARDS = {
    'qishui_hot': ('qishui', '热歌榜', '汽水热歌榜'),
    'qishui_new': ('qishui', '新歌榜', '汽水新歌榜'),
    'netease_hot': ('netease', '3778678', '网易云热歌榜'),
    'netease_new': ('netease', '3779629', '网易云新歌榜'),
    'netease_rise': ('netease', '19723756', '网易云飙升榜'),
}
AIHOT_API = 'https://aihot.news/api/v1/items?mode=selected&window=24h&limit=25'
AIHOT_HOME = 'https://aihot.news/?page=1'
FEIGUA_MUSIC = 'https://bz.feigua.cn/ranking/DailyHotVideoV2'
MUSIC_VIDEO = re.compile(r'弹唱|翻唱|独奏|指弹|清唱|乐器|合奏|电吉他|木吉他|架子鼓|声乐|驻唱|酒吧|Livehouse|编曲|混音|录音|一人多声部|一人乐队|音乐创意')
CONTENT_ERRORS = (ValueError, TypeError, KeyError, OverflowError, IndexError)


def download(url, user_agent='HotspotTrial/1.0'):
    request = Request(url, headers={'User-Agent': user_agent})
    with urlopen(request, timeout=12) as response:
        return response.read().decode('utf-8')


def error_details(source, error):
    if isinstance(error, HTTPError):
        code = f'http_{error.code}'
    elif isinstance(error, OSError):
        code = 'network_error'
    else:
        code = 'invalid_source_data'
    return {'source': source, 'code': code, 'message': str(error)}


def track_key(track):
    return track.get('url') or ' / '.join([track['title'], *track['artists']])


def music_board_changes(tracks, previous_ranks):
    # Compare only tracks present in both snapshots so a new entry cannot make every lower track look cooler.
    surviving = [track_key(track) for track in tracks if track_key(track) in previous_ranks]
    old_order = sorted(surviving, key=previous_ranks.get)
    old_positions = {key: i for i, key in enumerate(old_order)}
    current_positions = {key: i for i, key in enumerate(surviving)}
    changes = []
    for track in tracks:
        key = track_key(track)
        previous_rank = previous_ranks.get(key)
        if previous_rank is None:
            changes.append({**track, 'change': '新进榜', 'previous_rank': None})
        elif abs(old_positions[key] - current_positions[key]) >= 5:
            changes.append({**track, 'change': '名次明显变化', 'previous_rank': previous_rank})
    return changes


def chart_capture(board):
    captured = datetime.fromisoformat(board['captured_at'])
    if captured.tzinfo is None:
        raise ValueError('榜单采集时间没有时区')
    return captured


def snapshot_error(captured, now, previous):
    if now - captured > timedelta(hours=14):
        return 'snapshot_too_old'
    if previous.get('captured_at') and captured < chart_capture(previous):
        return 'older_than_baseline'
    return None


def valid_tracks(board):
    tracks = board['tracks']
    if not isinstance(tracks, list) or not tracks:
        raise ValueError('榜单曲目为空或格式异常')
    positions = set()
    for track in tracks:
        rank = track['rank']
        artists = track['artists']
        if (
            type(rank) is not int or rank < 1 or rank in positions
            or not isinstance(track['title'], str) or not track['title'].strip()
            or not isinstance(artists, list) or not all(isinstance(artist, str) for artist in artists)
            or (track.get('url') and not isinstance(track['url'], str))
        ):
            raise ValueError('榜单曲目缺少有效名次、歌名或歌手字段')
        positions.add(rank)
    return sorted(tracks, key=lambda track: track['rank'])


def collect_music(now, state, include_supporting=False):
    requested_boards = dict(MUSIC_BOARDS)
    if include_supporting:
        requested_boards.update(SUPPORTING_MUSIC_BOARDS)
    selected = {}
    errors = []
    for url in CHART_URLS:
        try:
            payload = json.loads(download(url))
            if not payload['ok'] or not isinstance(payload['boards'], list):
                raise ValueError('没有取得有效的榜单列表')
        except (OSError, *CONTENT_ERRORS) as error:
            errors.append(error_details(url, error))
            continue

        for key, (platform, source_key, name) in requested_boards.items():
            try:
                board = next(
                    (item for item in payload['boards'] if isinstance(item, dict)
                     and item.get('platform') == platform and item.get('board') == source_key),
                    None,
                )
                if board is None:
                    raise ValueError('该地址暂未返回此榜')
                captured = chart_capture(board)
                if captured > now + timedelta(minutes=10):
                    raise ValueError('采集时间晚于当前时间')
                tracks = valid_tracks(board)
                if key not in selected or captured > selected[key][0]:
                    selected[key] = (captured, url, board, tracks)
            except CONTENT_ERRORS as error:
                details = error_details(url, error)
                errors.append({**details, 'board': name})

        if len(selected) == len(requested_boards) and all(
            not snapshot_error(selected[key][0], now, state.get(source_key, {}))
            for key, (_, source_key, _) in requested_boards.items()
        ):
            break

    reports = {}
    for key, (_, source_key, name) in requested_boards.items():
        report = {
            'name': name, 'key': source_key, 'status': 'unavailable',
            'comparison': 'unavailable', 'tracks': [], 'changes': [],
        }
        item = selected.get(key)
        if item is None:
            reports[key] = {**report, 'error_code': 'no_usable_snapshot'}
            continue

        captured, url, board, tracks = item
        previous = state.get(source_key, {})
        previous_ranks = previous.get('ranks')
        current_ranks = {track_key(track): track['rank'] for track in tracks}
        status = 'available'
        comparison = 'unavailable'
        unusable = snapshot_error(captured, now, previous)
        if unusable:
            status = 'stale'
            report['error_code'] = unusable
        elif not previous_ranks:
            comparison = 'no_baseline'
        else:
            unchanged = current_ranks == previous_ranks
            if unchanged:
                status = 'unchanged'
            if captured == chart_capture(previous):
                comparison = 'same_snapshot' if unchanged else 'same_timestamp_changed'
            else:
                comparison = 'newer_snapshot'
        changes = music_board_changes(tracks, previous_ranks) if status == 'available' and previous_ranks else []
        reports[key] = {
            **report, 'status': status, 'comparison': comparison, 'source': url, 'captured_at': captured.isoformat(),
            'released_at': board.get('released_at'), 'compared_at': board.get('compared_at'),
            'baseline_captured_at': previous.get('captured_at'), 'tracks': tracks,
            'changes': changes,
        }
    return reports, errors


def qq_chart(now, name, chart_name, url):
    page = download(url, user_agent='Mozilla/5.0')
    scripts = re.findall(r'<script\b[^>]*\btype=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S)
    for script in scripts:
        graph = json.loads(script).get('@graph', [])
        chart = next(
            (item for item in graph if item.get('@type') == 'ItemList'
             and item.get('name') == chart_name and item.get('url') == url),
            None,
        )
        if chart is None:
            continue
        songs = [
            {'rank': row['position'], 'title': row['item']['name'], 'url': row['item']['url'],
             'artists': [artist['name'] for artist in row['item']['byArtist']]}
            for row in chart['itemListElement']
        ]
        return {
            'name': name, 'status': 'available', 'source': url,
            'captured_at': now.isoformat(), 'released_at': chart['dateModified'],
            'scope': 'public_web_preview', 'reported_total': chart.get('numberOfItems'),
            'tracks': valid_tracks({'tracks': songs}),
        }
    raise ValueError('QQ 音乐官网未提供已核对榜名和榜号的公开曲目')


def collect_ai():
    request = Request(AIHOT_API, headers={'User-Agent': 'aihot-api/2.0.0', 'Accept-Encoding': 'gzip'})
    with urlopen(request, timeout=12) as response:
        body = response.read()
    if body.startswith(b'\x1f\x8b'):
        body = gzip.decompress(body)
    payload = json.loads(body)
    return {'status': 'available', 'source': AIHOT_HOME, 'items': payload['items']}


def bilibili_music_candidates(day):
    url = f'{FEIGUA_MUSIC}/{day:%Y%m%d}/1/8.html'
    page = download(url, user_agent='Mozilla/5.0')
    captured = re.search(r'更新时间[：:]\s*(\d{4}-\d{2}-\d{2} [\d:]+)', page)
    if not captured or '新增播放' not in page or f'/{day:%Y%m%d}/' not in page:
        raise ValueError('无法确认音乐日榜时间或新增播放的口径')
    rows = re.split(r'<div\s+class="list-row"[^>]*>', page)[1:]
    if not rows:
        raise ValueError('榜页可访问，但未识别到作品列表')
    entries = []
    for row in rows:
        title = re.search(r'<a class="title rankjump\s*"[^>]*data-title="([^"]+)"', row)
        tags = re.search(r'\.data\("data",\s*(\[[^\n]*\])\)', row)
        if not title or not MUSIC_VIDEO.search(f'{unescape(title[1])} {tags[1] if tags else ""}'):
            continue
        rank = re.search(r'<span class="rank_index">\s*(\d+)\s*</span>', row)
        author = re.search(r'<span class="blogger-name">([^<]+)</span>', row)
        published = re.search(r'<span class="video-time">([^<]+)</span>', row)
        views = re.search(r'<div class="col-item import_red"[^>]*>\s*([\d.w万]+)\s*</div>', row)
        if not all((rank, author, published, views)):
            continue
        bvid = re.search(r'(?:bilibili\.com/video/|[?&]bvid=)(BV[A-Za-z0-9]{10})', row)
        entries.append({
            'rank': int(rank[1]), 'title': unescape(title[1]), 'author': unescape(author[1]),
            'published': published[1], 'views_added': views[1].replace('w', '万'),
            'url': f'https://www.bilibili.com/video/{bvid[1]}/' if bvid else None,
        })
    return {
        'status': 'available' if entries else 'no_candidates',
        'source': url, 'captured_at': captured[1], 'entries': entries[:8],
    }


def collect(now, music_state, include_bilibili=False, include_supporting=False):
    day = now.date() - timedelta(days=1)
    video = {
        'categories': category_catalog(),
        'bilibili_fallback': {'status': 'not_requested', 'entries': []},
    }
    extra = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        music_job = pool.submit(collect_music, now, music_state, include_supporting)
        ai_job = pool.submit(collect_ai)
        video_job = pool.submit(bilibili_music_candidates, day) if include_bilibili else None
        qq_jobs = {key: pool.submit(qq_chart, now, *board) for key, board in QQ_BOARDS.items()} if include_supporting else {}
        extra_job = pool.submit(collect_extra, now, download) if include_supporting else None
        music, errors = music_job.result()
        try:
            ai = ai_job.result()
        except (OSError, *CONTENT_ERRORS) as error:
            detail = error_details(AIHOT_HOME, error)
            errors.append(detail)
            ai = {'status': 'unavailable', 'source': AIHOT_HOME, 'error_code': detail['code'], 'items': []}
        if video_job is not None:
            try:
                video['bilibili_fallback'] = video_job.result()
            except (OSError, *CONTENT_ERRORS) as error:
                source = f'{FEIGUA_MUSIC}/{day:%Y%m%d}/1/8.html'
                detail = error_details(source, error)
                errors.append(detail)
                video['bilibili_fallback'] = {'status': 'unavailable', 'source': source, 'error_code': detail['code'], 'entries': []}
        for key, job in qq_jobs.items():
            try:
                music[key] = job.result()
            except (OSError, *CONTENT_ERRORS) as error:
                name, _, url = QQ_BOARDS[key]
                detail = error_details(url, error)
                errors.append(detail)
                music[key] = {'name': name, 'status': 'unavailable', 'source': url, 'error_code': detail['code'], 'tracks': []}
        if extra_job is not None:
            extra_music, extra = extra_job.result()
            music.update(extra_music)

    result = {'collected_at': now.isoformat(), 'music': music, 'video': video, 'ai': ai, 'errors': errors}
    if include_supporting:
        result['music'] = {key: music[key] for key in MUSIC_BOARDS}
        result['music_support'] = {key: chart for key, chart in music.items() if key not in MUSIC_BOARDS}
        result['extra_sources'] = extra
    return result


def read_state(path):
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'状态文件应为 JSON 对象：{path}')
    return data


def main():
    parser = argparse.ArgumentParser(description='采集音乐榜、音乐视频线索和 AI 行业资讯。')
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('collect', help='读取公开数据并写一份独立 JSON')
    command.add_argument('--output', type=Path, required=True, help='新输出文件，已有文件不会覆盖')
    command.add_argument('--music-state', type=Path, help='可选，只读抖音双榜监控进度')
    command.add_argument('--music-support', action='store_true', help='附读主流音乐平台辅助榜与创作者观察样本')
    command.add_argument('--bilibili-candidates', action='store_true', help='附查昨日 B 站音乐日榜候选')
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f'输出路径已存在，请另选新路径：{args.output}')
    try:
        music_state = read_state(args.music_state)
        for _, source_key, _ in MUSIC_BOARDS.values():
            if source_key not in music_state:
                continue
            baseline = music_state[source_key]
            chart_capture(baseline)
            if not isinstance(baseline['ranks'], dict) or not all(
                type(rank) is int and rank > 0 for rank in baseline['ranks'].values()
            ):
                raise ValueError(f'双榜进度缺少名次映射：{source_key}')
        result = collect(
            datetime.now(BEIJING), music_state, args.bilibili_candidates, args.music_support,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.write('\n')
    except (OSError, *CONTENT_ERRORS) as error:
        parser.error(str(error))
    print(args.output.absolute())


if __name__ == '__main__':
    main()
