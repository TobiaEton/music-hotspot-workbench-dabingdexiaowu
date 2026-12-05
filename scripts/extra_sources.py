"""Read additional public sources and keep unverified leads out of the report."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import unescape


KUGOU_BOARDS = {
    'kugou_rise': ('酷狗飙升榜', 'https://www.kugou.com/yy/rank/home/1-6666.html'),
    'kugou_short': ('酷狗短视频热歌榜', 'https://www.kugou.com/yy/rank/home/1-52144.html'),
}
QQ_BOARDS = {
    'qq_douyin': ('QQ 音乐抖音热歌榜', '抖音热歌榜', 'https://y.qq.com/n/ryqq_v2/toplist/60'),
    'qq_hot': ('QQ 音乐热歌榜', '热歌榜', 'https://y.qq.com/n/ryqq_v2/toplist/26'),
    'qq_new': ('QQ 音乐新歌榜', '新歌榜', 'https://y.qq.com/n/ryqq_v2/toplist/27'),
    'qq_rise': ('QQ 音乐流行指数榜', '流行指数榜', 'https://y.qq.com/n/ryqq_v2/toplist/4'),
}
KUWO_BOARDS = {
    'kuwo_hot': ('酷我热歌榜', 'https://m.kuwo.cn/newh5app/ranklist_detail/16'),
    'kuwo_new': ('酷我新歌榜', 'https://m.kuwo.cn/newh5app/ranklist_detail/17'),
    'kuwo_rise': ('酷我飙升榜', 'https://m.kuwo.cn/newh5app/ranklist_detail/93'),
}
MIGU_ENTRY = 'https://music.migu.cn/v5/'
DOUYIN_HOT = 'https://douhot.douyin.com/'
XINHONG = 'https://xh.newrank.cn/'
EXTRA_LINKS = {
    '抖音热点宝｜视频选题': DOUYIN_HOT,
    '新红｜小红书音乐视频候选': XINHONG,
    '咪咕尖叫榜': MIGU_ENTRY,
}
WATCHLIST = (
    ('故人多难留', '吉他弹唱', 'BV1gU1QzhENc'),
    ('别叫我虚哥Echo', '翻唱接力', 'BV1Mr1ezGEva'),
    ('王子为Z_Way', '编曲与混音', 'BV1JF4m157Gs'),
)


def kugou_chart(name, url, now, read):
    page = read(url)
    released = re.search(r'榜单更新于[：:]\s*(\d{4}-\d{2}-\d{2})', page)
    if not released or name.removeprefix('酷狗') not in page:
        raise ValueError('页面未提供可核对的榜名或榜期')
    rows = re.findall(
        r'<span class="pc_temp_num">\s*(?:<strong>)?(\d+)(?:</strong>)?\s*</span>\s*'
        r'(?:<span class="pc_temp_tips_l">(.*?)</span>\s*)?'
        r'<a\s+href="(https://www\.kugou\.com/mixsong/[^"<>]+)"[^>]+class="pc_temp_songname"[^>]*>'
        r'\s*([^<]+?)\s*<span[^>]*>\s*-\s*([^<]+)</span>',
        page, re.S,
    )
    tracks = [
        {'rank': int(rank), 'title': unescape(title).strip(), 'url': track_url,
         'artists': [unescape(artist).strip() for artist in re.split(r'[、，]', artists)],
         'is_new': '新入榜' in markers}
        for rank, markers, track_url, title, artists in rows
    ]
    if not tracks or len(tracks) != page.count('class="pc_temp_songname"'):
        raise ValueError('未读到完整的公开曲目列表')
    if len({row['rank'] for row in tracks}) != len(tracks):
        raise ValueError('公开曲目列表包含重复榜位')
    return {'name': name, 'source': url, 'status': 'available', 'tracks': tracks,
            'scope': 'public_web_preview', 'captured_at': now.isoformat(),
            'released_at': released[1]}


def kuwo_chart(name, url, now, read):
    page = read(url)
    released = re.search(r'>(\d{4}-\d{2}-\d{2})\s*更新<', page)
    if not released or name not in page:
        raise ValueError('酷我页面未提供可确认的榜名或榜期')
    rows = re.findall(
        r'class="numberTop wordType"[^>]*>\s*(\d+)\s*</div>.*?'
        r'class="wordBody_title wordType"[^>]*>([^<]+)</div>.*?'
        r'class="small wordType"[^>]*>([^<]+)</span>', page, re.S,
    )
    ids = {int(index) + 1: track_id for index, track_id in re.findall(r'\[(\d+)\]=\{id:(\d+),name:', page)}
    tracks = []
    for position, title, artist_album in rows[:20]:
        rank = int(position)
        artist = unescape(artist_album).partition('-')[0].strip()
        track_id = ids.get(rank)
        tracks.append({'rank': rank, 'title': unescape(title).strip(),
                       'artists': [value.strip() for value in re.split(r'[&、]', artist) if value.strip()],
                       'url': f'https://www.kuwo.cn/play_detail/{track_id}' if track_id else ''})
    if not tracks or len({track['rank'] for track in tracks}) != len(tracks):
        raise ValueError('酷我页面未提供可核查的曲目')
    return {'name': name, 'source': url, 'status': 'available', 'tracks': tracks,
            'scope': 'public_web_preview', 'captured_at': now.isoformat(), 'released_at': released[1]}


def entry_only(read, url, expected):
    if expected not in read(url):
        raise ValueError('网页未返回可确认的产品信息')
    return {'status': 'entry_only', 'note': '已读到入口，榜单和原帖数据需另查。'}


def sample_post(read, now, author, category, bvid):
    response = json.loads(read(f'https://api.bilibili.com/x/web-interface/view?bvid={bvid}'))
    if response['code'] != 0:
        raise ValueError('公开原帖数据暂不可读')
    item = response['data']
    if item['bvid'] != bvid or item['owner']['name'] != author:
        raise ValueError('作品与观察名单不符')
    metrics = {key: item['stat'][source] for key, source in
               [('likes', 'like'), ('comments', 'reply'), ('saves', 'favorite'), ('shares', 'share')]}
    if not all(type(value) is int and value >= 0 for value in metrics.values()):
        raise ValueError('作品互动不全')
    return {'status': 'available', 'author': author, 'category': category, 'title': item['title'],
            'url': f'https://www.bilibili.com/video/{bvid}/',
            'profile': f'https://space.bilibili.com/{item["owner"]["mid"]}',
            'published_at': datetime.fromtimestamp(item['pubdate'], now.tzinfo).isoformat(),
            'checked_at': now.isoformat(), **metrics}


def collect_extra(now, downloader):
    def read(url):
        return downloader(url, user_agent='Mozilla/5.0')

    def attempt(function, *args):
        try:
            return function(*args)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            status = 'unavailable' if isinstance(error, OSError) else 'unverified'
            return {'status': status, 'note': str(error)}

    tasks = {
        'kugou_rise': (kugou_chart, *KUGOU_BOARDS['kugou_rise'], now, read),
        'kugou_short': (kugou_chart, *KUGOU_BOARDS['kugou_short'], now, read),
        'douyin_hot': (entry_only, read, DOUYIN_HOT, '抖音热点宝'),
        'xinhong': (entry_only, read, XINHONG, '新红'),
        'migu': (entry_only, read, MIGU_ENTRY, '咪咕音乐'),
    }
    tasks.update({key: (kuwo_chart, name, url, now, read) for key, (name, url) in KUWO_BOARDS.items()})
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = {key: pool.submit(attempt, *args) for key, args in tasks.items()}
        watchlist = [pool.submit(attempt, sample_post, read, now, *seed) for seed in WATCHLIST]
        results = {key: job.result() for key, job in jobs.items()}
    boards = {}
    for key, (name, url) in {**KUGOU_BOARDS, **KUWO_BOARDS}.items():
        board = results.pop(key)
        boards[key] = {'name': name, 'source': url, 'tracks': [], **board}
    results['watchlist'] = [{'author': seed[0], 'category': seed[1],
                             'url': f'https://www.bilibili.com/video/{seed[2]}/', **job.result()}
                            for seed, job in zip(WATCHLIST, watchlist)]
    return boards, results
