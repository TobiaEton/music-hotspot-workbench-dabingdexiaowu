#!/usr/bin/env python3
"""Validate, archive, and render local music hotspot workbench reports."""

import argparse
from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit

from video_categories import VIDEO_CATEGORIES, category_catalog


TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "workbench.html"
TEMPLATE_MARKER = "__WORKBENCH_DATA__"
ARCHIVE_DIR = "日报归档"
SNAPSHOT_DIR = "取数快照"
THEME_FILE = "工作台风格.json"
TEMPLATE_FILE = "工作台模板.html"
OUTPUT_NAME = "热点监控工作台.html"
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
SNAPSHOT_PATTERN = re.compile(r"[0-9]{8}T[0-9]{12}Z--[0-9]{4}-[0-9]{2}-[0-9]{2}")
METRIC_PATTERN = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?\s*(?:万|亿)?")
RUN_KINDS = ("manual", "scheduled")
AI_MILESTONES = ("announced", "features", "trial", "available", "weights_pending", "weights")
THEME_OPTIONS = {
    "preset": ("xiaowu", "paper"),
    "density": ("comfortable", "compact"),
    "layout": ("columns", "stacked"),
    "font": ("ink", "system"),
}
DEFAULT_THEME = {
    "preset": "paper",
    "density": "comfortable",
    "layout": "columns",
    "font": "system",
}


def object_at(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} 应为对象")
    return value


def list_at(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} 应为列表")
    return value


def text_at(value, label, optional=False):
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError(f"{label} 应为{'文本' if optional else '非空文本'}")
    return value


def positive_whole_at(value, label):
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} 应为正整数")


def metric_at(value, label):
    if type(value) is int and value >= 0:
        return
    if isinstance(value, str) and METRIC_PATTERN.fullmatch(value.strip()):
        return
    raise ValueError(f"{label} 应为明确的互动数，例如 0、1,230 或 2.9 万")


def day_at(value, label):
    text_at(value, label)
    if not DATE_PATTERN.fullmatch(value):
        raise ValueError(f"{label} 应为 YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} 不是有效日期") from exc


def timestamp_at(value, label):
    text_at(value, label)
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        parsed = datetime.fromisoformat(normalized)
        if parsed.utcoffset() is not None:
            return
    except ValueError:
        pass
    raise ValueError(f"{label} 应为带时区的时间，例如 2026-12-05T15:00:00+08:00")


def url_at(value, label):
    text_at(value, label)
    try:
        parts = urlsplit(value)
        if (
            value == value.strip()
            and not any(char.isspace() or ord(char) < 32 for char in value)
            and parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.username is None
            and parts.password is None
        ):
            return
    except ValueError:
        pass
    raise ValueError(f"{label} 应为可点击的 http 或 https 网址")


def validate_music(music):
    music = object_at(music, "music")
    text_at(music.get("note"), "music.note", optional=True)
    groups = object_at(music.get("groups"), "music.groups")
    for key in ("multi", "rising", "bgm"):
        field = f"music.groups.{key}"
        for index, song in enumerate(list_at(groups.get(key), field), start=1):
            label = f"{field}[{index}]"
            song = object_at(song, label)
            for name in ("title", "artist", "summary", "action"):
                text_at(song.get(name), f"{label}.{name}")
            url_at(song.get("url"), f"{label}.url")
            if song.get("playback") not in ("verified", "earlier", "unchecked"):
                raise ValueError(f"{label}.playback 应为 verified、earlier 或 unchecked")
            ranks = list_at(song.get("ranks"), f"{label}.ranks")
            if not ranks:
                raise ValueError(f"{label}.ranks 需要至少一项榜位证据")
            for rank in ranks:
                rank = object_at(rank, f"{label}.ranks")
                text_at(rank.get("label"), f"{label}.ranks.label")
                positive_whole_at(rank.get("rank"), f"{label}.ranks.rank")
                url_at(rank.get("url"), f"{label}.ranks.url")

    for index, chart in enumerate(list_at(music.get("charts"), "music.charts"), start=1):
        label = f"music.charts[{index}]"
        chart = object_at(chart, label)
        text_at(chart.get("name"), f"{label}.name")
        url_at(chart.get("url"), f"{label}.url")
        timestamp_at(chart.get("captured_at"), f"{label}.captured_at")
        released = chart.get("released_at")
        if released is not None and released != "":
            if isinstance(released, str) and DATE_PATTERN.fullmatch(released):
                day_at(released, f"{label}.released_at")
            else:
                timestamp_at(released, f"{label}.released_at")
        for track in list_at(chart.get("tracks"), f"{label}.tracks"):
            track = object_at(track, f"{label}.tracks")
            positive_whole_at(track.get("rank"), f"{label}.tracks.rank")
            text_at(track.get("title"), f"{label}.tracks.title")
            if "url" in track:
                url_at(track["url"], f"{label}.tracks.url")
            for artist in list_at(track.get("artists"), f"{label}.tracks.artists"):
                text_at(artist, f"{label}.tracks.artists")


def validate_videos(section):
    section = object_at(section, "videos")
    text_at(section.get("note"), "videos.note", optional=True)
    seen = set()
    for index, item in enumerate(list_at(section.get("items"), "videos.items"), start=1):
        label = f"videos.items[{index}]"
        item = object_at(item, label)
        for key in ("title", "reason", "author"):
            text_at(item.get(key), f"{label}.{key}")
        post_url = item.get("url")
        url_at(post_url, f"{label}.url")
        parts = urlsplit(post_url)
        post_key = (parts.hostname, parts.path.rstrip("/"))
        if post_key in seen:
            raise ValueError(f"{label}.url 与同栏另一条原帖重复")
        seen.add(post_key)
        timestamp_at(item.get("published_at"), f"{label}.published_at")
        validate_video_reading(item, label)
        if item.get("status") not in ("new", "reviewed"):
            raise ValueError(f"{label}.status 应为 new 或 reviewed")
        if "categories" in item:
            categories = list_at(item["categories"], f"{label}.categories")
            if not categories or any(not isinstance(key, str) or key not in VIDEO_CATEGORIES for key in categories):
                raise ValueError(f"{label}.categories 应为已有赛道")
            if len(categories) != len(set(categories)):
                raise ValueError(f"{label}.categories 包含重复赛道")
        if "previous" in item:
            previous = object_at(item["previous"], f"{label}.previous")
            validate_video_reading(previous, f"{label}.previous")
            if datetime.fromisoformat(previous["checked_at"].replace("Z", "+00:00")) >= datetime.fromisoformat(item["checked_at"].replace("Z", "+00:00")):
                raise ValueError(f"{label}.previous 取数时间必须早于本轮")


def validate_video_reading(item, label):
    timestamp_at(item.get("checked_at"), f"{label}.checked_at")
    for key in ("likes", "comments", "saves", "shares"):
        metric_at(item.get(key), f"{label}.{key}")


def validate_ai(section):
    section = object_at(section, "ai")
    text_at(section.get("note"), "ai.note", optional=True)
    for index, item in enumerate(list_at(section.get("items"), "ai.items"), start=1):
        label = f"ai.items[{index}]"
        item = object_at(item, label)
        for key in ("title", "summary", "why", "source", "category"):
            text_at(item.get(key), f"{label}.{key}")
        url_at(item.get("url"), f"{label}.url")
        day_at(item.get("published_at"), f"{label}.published_at")
        if "topic_key" in item:
            text_at(item["topic_key"], f"{label}.topic_key")
        if "milestone" in item and item["milestone"] not in AI_MILESTONES:
            raise ValueError(f"{label}.milestone 应为 {'、'.join(AI_MILESTONES)}")
        if "previous_urls" in item:
            for url in list_at(item["previous_urls"], f"{label}.previous_urls"):
                url_at(url, f"{label}.previous_urls")


def validate_report(report):
    report = object_at(report, "日报")
    day_at(report.get("date"), "date")
    timestamp_at(report.get("updated_at"), "updated_at")
    validate_music(report.get("music"))
    validate_videos(report.get("videos"))
    if "ai" in report:
        validate_ai(report["ai"])
    for source in list_at(report.get("sources"), "sources"):
        source = object_at(source, "sources")
        text_at(source.get("label"), "sources.label")
        url_at(source.get("url"), "sources.url")
    for note in list_at(report.get("notes"), "notes"):
        text_at(note, "notes")
    return report


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 字段重复（{key}）")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f"JSON 包含无效数值（{value}）")


def load_json(path):
    try:
        return json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=unique_fields,
            parse_constant=invalid_constant,
        )
    except (UnicodeError, ValueError) as exc:
        raise ValueError(f"{path.name} 读取失败（{exc}）") from exc


def read_report(path):
    try:
        return validate_report(load_json(path))
    except ValueError as exc:
        raise ValueError(f"{path.name} 的日报校验失败（{exc}）") from exc


def load_archive(path):
    if path.is_symlink():
        raise ValueError(f"{path.name} 应为工作区内的普通目录")
    reports = {}
    if not path.exists():
        return reports
    for file in sorted(path.iterdir()):
        if file.suffix != ".json" or not DATE_PATTERN.fullmatch(file.stem):
            continue
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"{file.name} 应为工作区内的普通文件")
        report = read_report(file)
        if report["date"] != file.stem:
            raise ValueError(f"{file.name} 与日报中的 date 不一致")
        reports[report["date"]] = report
    return reports


def snapshot_id(report):
    stamp = datetime.fromisoformat(report["updated_at"].replace("Z", "+00:00"))
    utc_id = stamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{utc_id}--{report['date']}"


def snapshot_updates(path, reports, incoming, kind):
    """Keep verified reports by successful run time, including same-day runs."""
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"{path.name} 应为工作区内的普通目录")
    snapshots = {}
    for file in sorted(path.iterdir()):
        if file.suffix != ".json" or not SNAPSHOT_PATTERN.fullmatch(file.stem):
            continue
        if file.is_symlink() or not file.is_file():
            raise ValueError(f"{file.name} 应为工作区内的普通文件")
        record = object_at(load_json(file), file.name)
        report = validate_report(record.get("report"))
        if record.get("kind") not in (*RUN_KINDS, "archive") or snapshot_id(report) != file.stem:
            raise ValueError(f"{file.name} 的取数类型或时间不一致")
        snapshots[file.stem] = record

    changes = {}
    for report in reports.values():
        identifier = snapshot_id(report)
        if identifier not in snapshots:
            record = {"kind": "archive", "report": report}
            snapshots[identifier] = changes[identifier] = record

    if incoming is not None:
        identifier = snapshot_id(incoming)
        previous = snapshots.get(identifier)
        if previous and previous["kind"] in RUN_KINDS:
            kind = previous["kind"]
        record = {"kind": kind, "report": incoming}
        if record != previous:
            snapshots[identifier] = changes[identifier] = record

    writes = [(path / f"{identifier}.json", json_file(record)) for identifier, record in changes.items()]
    return snapshots, writes


def load_theme(path):
    if path.is_symlink():
        raise ValueError(f"{path.name} 应为工作区内的普通文件")
    configured = object_at(load_json(path), path.name) if path.exists() else {}
    unknown = configured.keys() - THEME_OPTIONS.keys() - {"accent"}
    if unknown:
        raise ValueError(f"{path.name} 包含未知字段（{', '.join(sorted(unknown))}）")

    theme = {}
    for key, options in THEME_OPTIONS.items():
        value = configured.get(key, DEFAULT_THEME[key])
        if value not in options:
            raise ValueError(f"风格字段 {key} 请选择 {' 或 '.join(options)}")
        theme[key] = value
    accent = configured.get("accent")
    if accent:
        if not isinstance(accent, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
            raise ValueError("accent 应为 #RRGGBB，例如 #FFC200")
        theme["accent"] = accent
    elif accent not in (None, ""):
        raise ValueError("accent 留空即可使用当前预设的颜色")
    return theme


def report_html(reports, theme, template_path, snapshots=None):
    template = template_path.read_text(encoding="utf-8-sig")
    if template.count(TEMPLATE_MARKER) != 1:
        raise ValueError(f"{template_path.name} 需要恰好一个日报数据入口")
    data = {
        "reports": [{field: value for field, value in reports[key].items() if field != "topics"}
                    for key in sorted(reports, reverse=True)],
        "theme": theme,
        "video_categories": category_catalog(),
    }
    if snapshots is not None:
        data["runs"] = []
        for identifier, record in sorted(snapshots.items(), reverse=True):
            report = record["report"]
            run = {"id": identifier, "kind": record["kind"]}
            if reports.get(report["date"]) == report:
                run["reportDate"] = report["date"]
            else:
                run["report"] = {
                    "date": report["date"],
                    "updated_at": report["updated_at"],
                    "music": {"charts": report["music"]["charts"]},
                    "videos": {"items": report["videos"]["items"]},
                }
                if "ai" in report:
                    run["report"]["ai"] = {"items": report["ai"]["items"]}
            data["runs"].append(run)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    safe_payload = (
        payload.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return template.replace(TEMPLATE_MARKER, safe_payload)


def json_file(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


@contextmanager
def workspace_lock(workspace):
    lock_path = workspace / ".music-hotspot-workbench.lock"
    if lock_path.is_symlink():
        raise ValueError(f"{lock_path.name} 应为工作区内的普通文件")
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def stage_bytes(path, content, temporary):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        staged = Path(stream.name)
        temporary.append(staged)
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    return staged


def commit(changes):
    """Stage every file first and restore any earlier writes if a later rename fails."""
    temporary = []
    staged = []
    replaced = []
    try:
        for path, content in changes:
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(f"{path.name} 应为工作区内的普通文件")
            backup = stage_bytes(path, path.read_bytes(), temporary) if path.exists() else None
            staged.append((path, stage_bytes(path, content.encode("utf-8"), temporary), backup))
        for path, fresh, backup in staged:
            os.replace(fresh, path)
            replaced.append((path, backup))
    except BaseException:
        for path, backup in reversed(replaced):
            if backup is not None:
                os.replace(backup, path)
            else:
                path.unlink(missing_ok=True)
        raise
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)


def dashboard_name(value):
    if (
        not value.lower().endswith(".html")
        or not value[:-5].strip()
        or any(char in value for char in '/\\<>:"|?*')
        or any(ord(char) < 32 for char in value)
    ):
        raise argparse.ArgumentTypeError("请填工作区内的 .html 文件名")
    return value


def parser():
    cli = argparse.ArgumentParser(description="管理本地音乐热点日报和工作台")
    commands = cli.add_subparsers(dest="command", required=True)
    for name, purpose in (
        ("publish", "归档日报并更新工作台"),
        ("rebuild", "用已归档日报重新生成工作台"),
        ("list", "查看已归档日期"),
    ):
        command = commands.add_parser(name, help=purpose)
        command.add_argument("--workspace", required=True, type=Path, help="学员自己的工作区目录")
        if name in ("publish", "rebuild"):
            command.add_argument("--output-name", default=OUTPUT_NAME, type=dashboard_name)
            command.add_argument("--template", type=Path, help=f"可选的 HTML 模板，默认先读取工作区的 {TEMPLATE_FILE}")
        if name == "publish":
            command.add_argument("--input", required=True, type=Path, help="当日核验后的日报 JSON")
            command.add_argument("--run-kind", choices=RUN_KINDS, default="manual",
                                 help="快照标为手动取数或定时取数")
    validation = commands.add_parser("validate", help="检查日报格式")
    validation.add_argument("--input", required=True, type=Path, help="待检查的日报 JSON")
    return cli


def run(args):
    incoming = read_report(args.input) if args.command in ("publish", "validate") else None
    if args.command == "validate":
        print(f"{incoming['date']} 日报格式通过检查")
        return

    workspace = args.workspace.expanduser().resolve()
    archive = workspace / ARCHIVE_DIR
    if args.command == "list":
        print("\n".join(sorted(load_archive(archive), reverse=True)))
        return

    if args.command == "publish":
        workspace.mkdir(parents=True, exist_ok=True)
    if not workspace.is_dir():
        raise ValueError("工作区目录不存在，请先发布一份日报")

    with workspace_lock(workspace):
        reports = load_archive(archive)
        if not reports and incoming is None:
            raise ValueError("该工作区还没有可生成的日报，请先发布一份")
        theme_path = workspace / THEME_FILE
        theme = load_theme(theme_path)
        snapshot_path = workspace / SNAPSHOT_DIR
        snapshot_path.mkdir(exist_ok=True)
        snapshots, changes = snapshot_updates(snapshot_path, reports, incoming, getattr(args, "run_kind", None))
        if incoming is not None:
            incoming_day = incoming["date"]
            existing = reports.get(incoming_day)
            if existing is None or snapshot_id(incoming) >= snapshot_id(existing):
                reports[incoming_day] = incoming
                changes.append((archive / f"{incoming_day}.json", json_file(incoming)))
        dashboard = workspace / args.output_name
        workspace_template = workspace / TEMPLATE_FILE
        template_path = args.template.expanduser() if args.template else workspace_template
        if args.template is None and not workspace_template.exists():
            template_path = TEMPLATE
        page = report_html(reports, theme, template_path, snapshots)
        if not theme_path.exists():
            changes.append((theme_path, json_file(theme)))
        changes.append((dashboard, page))
        archive.mkdir(exist_ok=True)
        commit(changes)
    print(dashboard)


def main():
    args = parser().parse_args()
    try:
        run(args)
    except (OSError, ValueError) as exc:
        print(f"未能完成。{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
