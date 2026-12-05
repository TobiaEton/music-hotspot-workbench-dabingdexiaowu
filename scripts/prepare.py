#!/usr/bin/env python3
"""Turn public snapshots into an editable, conservatively labeled report."""
import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from extra_sources import EXTRA_LINKS, KUGOU_BOARDS, KUWO_BOARDS, QQ_BOARDS


BEIJING = timezone(timedelta(hours=8))
BOARDS = {
    'hot': ('抖音热歌', 'https://xingyuan.beer/board/douyin/douyin-music-hot'),
    'rise': ('抖音飙升', 'https://xingyuan.beer/board/douyin/douyin-music-rise'),
    'qishui_hot': ('汽水热歌', 'https://xingyuan.beer/board/qishui/qishui-hot'),
    'qishui_new': ('汽水新歌', 'https://xingyuan.beer/board/qishui/qishui-new'),
    'netease_hot': ('网易云热歌', 'https://xingyuan.beer/board/netease/netease-hot'),
    'netease_new': ('网易云新歌', 'https://xingyuan.beer/board/netease/netease-new'),
    'netease_rise': ('网易云飙升', 'https://xingyuan.beer/board/netease/netease-rise'),
    **KUGOU_BOARDS,
    **KUWO_BOARDS,
    **{key: (name, url) for key, (name, _, url) in QQ_BOARDS.items()},
}
BGM = re.compile(r'伴奏|纯音乐|纯音|氛围|remix|剪辑|降速|变速|纯享|\bbgm\b|\bdj\b', re.I)


def identity(song):
    def normalized(text):
        value = unicodedata.normalize('NFKC', text).casefold()
        return ' '.join(value.split())

    return normalized(song['title']), tuple(sorted(normalized(artist) for artist in song['artists']))


def playable_rows(board):
    for song in board.get('tracks', []):
        url = song.get('url')
        if not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        if parsed.scheme in {'http', 'https'} and parsed.hostname and song.get('artists'):
            yield song


def make_song(records, summary):
    links = []
    for key, song in records:
        label, url = BOARDS[key]
        links.append({'label': label, 'rank': song['rank'], 'url': url})
    _, first = records[0]
    return {
        'title': first['title'], 'artist': '、'.join(first['artists']), 'ranks': links,
        'summary': summary, 'url': first['url'], 'playback': 'unchecked',
        'action': '原声页' if urlsplit(first['url']).path.startswith('/music/') else '曲目页',
    }


def prepare(raw):
    when = datetime.fromisoformat(raw['collected_at'].replace('Z', '+00:00'))
    if when.tzinfo is None:
        raise ValueError('取数记录缺少时区')
    original = {**raw['music'], **raw.get('music_support', {})}
    collected = {key: {**original[key], 'tracks': original[key]['tracks'][:20]}
                 for key in BOARDS if original.get(key, {}).get('tracks')}
    charts, grouped = [], {}
    for key, board in collected.items():
        label, url = BOARDS[key]
        charts.append({
            'name': board['name'], 'url': url, 'captured_at': board['captured_at'],
            'released_at': board.get('released_at') or '',
            'tracks': [{k: song[k] for k in ('rank', 'title', 'artists', 'url') if song.get(k) is not None and song.get(k) != ''}
                       for song in board['tracks']],
        })
        for song in playable_rows(board):
            grouped.setdefault(identity(song), {}).setdefault(key, song)

    multi = []
    available = [(key, entries) for key, entries in grouped.items()
                 if len(entries) >= 2 and not BGM.search(key[0])]
    available.sort(key=lambda pair: (-len(pair[1]), min(song['rank'] for song in pair[1].values())))
    occupied = set()
    for song_id, entries in available[:8]:
        ordered = sorted(entries.items(), key=lambda pair: (pair[0] in {'hot', 'rise'}, pair[1]['rank']))
        detail = f'同歌名、同歌手见于 {len(entries)} 张榜。'
        if 'kugou_short' in entries:
            detail += f'酷狗短视频榜期为 {collected["kugou_short"]["released_at"]}。'
        multi.append(make_song(ordered, detail))
        occupied.add(song_id)

    rising = []
    for key, label, limit in [('rise', '抖音飙升榜', 5), ('netease_rise', '网易云飙升榜', 3),
                              ('kugou_rise', '酷狗飙升榜', 3), ('qq_rise', 'QQ 音乐流行指数榜', 2),
                              ('kuwo_rise', '酷我飙升榜', 2)]:
        selection = [song for song in playable_rows(collected.get(key, {})) if identity(song) not in occupied]
        for song in selection[:limit]:
            same_snapshot = collected[key].get('comparison') == 'same_snapshot'
            if key in {'kugou_rise', 'qq_rise', 'kuwo_rise'}:
                timing = f'，榜期为 {collected[key]["released_at"]}。'
            else:
                timing = '，本轮沿用上一份快照。' if same_snapshot else '，这里显示榜位。'
            rising.append(make_song([(key, song)], f'{label}第 {song["rank"]} 名{timing}'))
            occupied.add(identity(song))

    bgm = []
    for key in ('hot', 'rise', 'qishui_hot', 'kugou_short'):
        limit = len(bgm) + 2 if key == 'kugou_short' else 7
        for song in playable_rows(collected.get(key, {})):
            if len(bgm) >= limit:
                break
            if identity(song) in occupied or not BGM.search(song['title']):
                continue
            detail = '上榜名称带有配乐或剪辑版提示，可先试听核对。'
            if key == 'kugou_short':
                detail += f'酷狗本期榜单日期为 {collected[key]["released_at"]}。'
            bgm.append(make_song([(key, song)], detail))
            occupied.add(identity(song))

    sources = [{'label': label, 'url': url} for label, url in EXTRA_LINKS.items()]
    sources.append({'label': 'AIHOT 精选', 'url': 'https://aihot.news/?page=1'})
    notes = []
    extra = raw.get('extra_sources', {})
    for key, label in [('douyin_hot', '抖音热点宝'), ('xinhong', '新红视频候选'), ('migu', '咪咕尖叫榜')]:
        item = extra.get(key, {})
        if item.get('status') == 'entry_only':
            notes.append(f'{label}本轮仅核到入口，榜单或作品数据待核。')
        elif item:
            notes.append(f'{label}本轮未取到可核数据。')
    watchlist = extra.get('watchlist', [])
    for item in watchlist:
        sources.append({'label': f'创作者观察｜{item["author"]}（{item["category"]}）',
                        'url': item.get('profile') or item['url']})
    if watchlist:
        checked = sum(item['status'] == 'available' for item in watchlist)
        notes.append(f'创作者观察读到 {checked}/{len(watchlist)} 条样本的原帖互动。')
    ai_note = '已读取 AIHOT 精选线索，摘要和影响待对照原始来源。' if raw.get('ai', {}).get('status') == 'available' else 'AIHOT 本轮未取到精选线索。'
    unavailable = [BOARDS[k][0] for k in original if k in BOARDS and k not in collected]
    music_note = ('已读取 ' + str(len(charts)) + ' 张音乐榜，试听状态等待实查。') if charts else '本轮音乐榜暂未取到。'
    if unavailable:
        music_note += '缺数：' + '、'.join(unavailable) + '。'
    return {
        'date': when.astimezone(BEIJING).date().isoformat(), 'updated_at': when.isoformat(),
        'music': {'groups': {'multi': multi, 'rising': rising, 'bgm': bgm}, 'charts': charts, 'note': music_note},
        'ai': {'items': [], 'note': ai_note},
        'videos': {'items': [], 'note': '等待确认原帖画面、近期热度和同一时点的赞评藏转。'},
        'sources': sources, 'notes': notes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        report = prepare(json.loads(args.input.read_text(encoding='utf-8')))
        with args.output.open('x', encoding='utf-8') as file:
            print(json.dumps(report, ensure_ascii=False, indent=2), file=file)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f'准备日报草稿失败：{error}', file=sys.stderr)
        return 1
    print(args.output.resolve())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
