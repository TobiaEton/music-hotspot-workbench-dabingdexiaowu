"""Music video categories and first-party search links used by the workbench."""

from urllib.parse import quote


VIDEO_CATEGORIES = {
    'electric-guitar': ('电吉他', '电吉他 solo 电吉他改编'),
    'acoustic-guitar': ('木吉他', '木吉他弹唱 吉他指弹'),
    'drums': ('架子鼓', '架子鼓翻打 鼓手'),
    'teaching': ('音乐教学', '吉他 架子鼓 声乐 音乐教学'),
    'resident': ('驻唱', '驻唱 弹唱 小酒馆'),
    'bar': ('酒吧演出', '酒吧现场 乐队演出 Livehouse'),
    'ensemble': ('乐队与合奏', '乐队合奏 网友接唱 贝斯 合唱'),
    'production': ('编曲与录音混音', '编曲 混音 录音 音乐制作'),
}


def category_catalog():
    return [
        {'key': key, 'label': label, 'query': query, 'sources': [
            {'label': '抖音', 'url': f'https://www.douyin.com/search/{quote(label)}'},
            {'label': 'B 站', 'url': f'https://search.bilibili.com/all?keyword={quote(label)}'},
            {'label': '小红书', 'url': f'https://www.xiaohongshu.com/search_result?keyword={quote(label)}'},
        ]}
        for key, (label, query) in VIDEO_CATEGORIES.items()
    ]
