

from __future__ import annotations

import json
import re
import ssl
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    import os
    import sys

    try:
        sys.path.append("..")
        from base.spider import Spider as _BaseSpider
    except Exception:
        class _BaseSpider(object):
            pass

try:
    import requests as _requests
except Exception:
    _requests = None

try:
    import urllib3

    urllib3.disable_warnings()
except Exception:
    pass


SITE = "https://huashijie.tv"
API = SITE + "/api.php"
UA = (
    "Mozilla/5.0 (Linux; Android 12; SM-G981B) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Referer": SITE + "/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
PLAY_HEADERS = {
    "User-Agent": UA,
    "Referer": SITE + "/",
}

PAGE_SIZE = 20
ORDERBY = "pubdate"

CATEGORY_TREE = [
    {
        "type_id": "1",
        "type_name": "电影",
        "sub": [
            ["全部", ""],
            ["动作片", "6"],
            ["喜剧片", "7"],
            ["爱情片", "8"],
            ["科幻片", "9"],
            ["恐怖片", "10"],
            ["战争片", "12"],
            ["犯罪片", "20"],
            ["动漫片", "21"],
        ],
    },
    {
        "type_id": "2",
        "type_name": "连续剧",
        "sub": [
            ["全部", ""],
            ["国产剧", "13"],
            ["港台剧", "14"],
            ["日韩剧", "15"],
            ["欧美剧", "16"],
            ["海外剧", "25"],
        ],
    },
    {
        "type_id": "3",
        "type_name": "综艺",
        "sub": [
            ["全部", ""],
            ["大陆综艺", "26"],
            ["日韩综艺", "27"],
            ["港台综艺", "28"],
            ["欧美综艺", "29"],
            ["海外综艺", "30"],
        ],
    },
    {
        "type_id": "4",
        "type_name": "动漫",
        "sub": [
            ["全部", ""],
            ["国产动漫", "31"],
            ["日本动漫", "32"],
            ["欧美动漫", "33"],
            ["海外动漫", "34"],
        ],
    },
    {"type_id": "37", "type_name": "短剧", "sub": []},
    {"type_id": "38", "type_name": "纪录片", "sub": []},
]

_KNOWN_IDS = set()
for _c in CATEGORY_TREE:
    _KNOWN_IDS.add(_c["type_id"])
    for _n, _v in _c["sub"]:
        if _v:
            _KNOWN_IDS.add(_v)

_CACHE = {}
_CACHE_MAX = 80
_SEP = "|"


# ---------------------------------------------------------------- 小工具

def _clean(value):
    if value is None:
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    return "" if text == "/" else text


def _abs_url(value):
    url = _clean(value)
    if not url:
        return ""
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return SITE + url
    return url


def _to_int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _cache_get(key, ttl):
    if ttl <= 0:
        return None
    row = _CACHE.get(key)
    if not row:
        return None
    if time.time() - row[0] > ttl:
        _CACHE.pop(key, None)
        return None
    return row[1]


def _cache_put(key, value):
    if len(_CACHE) >= _CACHE_MAX:
        for old in list(_CACHE.keys())[: _CACHE_MAX // 2]:
            _CACHE.pop(old, None)
    _CACHE[key] = (time.time(), value)


def _http_get(url, timeout=12, retry=1):
    """先 requests，没有就走 urllib。TVBox 内置 python 通常没有 requests。"""
    last = None
    for attempt in range(retry + 1):
        try:
            if _requests is not None:
                resp = _requests.get(url, headers=HEADERS, timeout=timeout, verify=False)
                resp.encoding = "utf-8"
                if resp.status_code == 200 and resp.text:
                    return resp.text
                last = "HTTP %s" % resp.status_code
            else:
                req = Request(url, headers=HEADERS)
                try:
                    ctx = ssl._create_unverified_context()
                except Exception:
                    ctx = None
                if ctx is not None:
                    resp = urlopen(req, timeout=timeout, context=ctx)
                else:
                    resp = urlopen(req, timeout=timeout)
                raw = resp.read()
                resp.close()
                if raw:
                    return raw.decode("utf-8", "ignore")
                last = "empty body"
        except Exception as err:
            last = err
        if attempt < retry:
            time.sleep(0.3 * (attempt + 1))
    raise RuntimeError("request failed: %s" % last)


def _api(path, params=None, ttl=0):
    """统一调接口，返回 info 字段；任何异常都返回 {}，不往上抛。"""
    url = API + path
    if params:
        url = url + ("&" if "?" in url else "?") + urlencode(params)
    if ttl:
        cached = _cache_get("api:" + url, ttl)
        if cached is not None:
            return cached
    info = {}
    try:
        text = _http_get(url)
        data = json.loads(text)
        if isinstance(data, dict) and str(data.get("code")) == "1":
            info = data.get("info")
            if not isinstance(info, dict):
                info = {}
    except Exception:
        info = {}
    if ttl:
        _cache_put("api:" + url, info)
    return info


def _item_of(row):
    if not isinstance(row, dict):
        return None
    vod_id = _clean(row.get("vod_id") or row.get("id"))
    name = _clean(row.get("vod_name") or row.get("name"))
    if not vod_id or not name:
        return None
    item = {
        "vod_id": vod_id,
        "vod_name": name,
        "vod_pic": _abs_url(row.get("vod_pic") or row.get("pic")),
        "vod_remarks": _clean(row.get("vod_remarks") or row.get("remarks")),
    }
    year = _clean(row.get("vod_year") or row.get("year"))
    if year:
        item["vod_year"] = year
    area = _clean(row.get("vod_area") or row.get("area"))
    if area:
        item["vod_area"] = area
    return item


def _items_of(rows):
    out = []
    if not isinstance(rows, list):
        return out
    for row in rows:
        item = _item_of(row)
        if item:
            out.append(item)
    return out


def _page_count(total):
    total = _to_int(total)
    if total <= 0:
        return 1
    return (total + PAGE_SIZE - 1) // PAGE_SIZE


def _token(vod_id, sid, nid):
    return "%s%s%s%s%s%s%s" % ("hsj", _SEP, vod_id, _SEP, sid, _SEP, nid)


def _untoken(raw):
    text = str(raw or "").strip()
    parts = text.split(_SEP)
    if len(parts) >= 4 and parts[0] == "hsj":
        return parts[1], parts[2], parts[3]
    nums = re.findall(r"\d+", text)
    if len(nums) >= 3:
        return nums[-3], nums[-2], nums[-1]
    if len(nums) == 1:
        return nums[0], "1", "1"
    return "", "1", "1"


def _detail_info(vod_id):
    if not vod_id:
        return {}
    info = _api("/vod/get_detail", {"vod_id": vod_id}, ttl=300)
    return info if isinstance(info, dict) else {}


def _line_flag(line, index):
    player = line.get("player_info")
    if not isinstance(player, dict):
        player = {}
    name = _clean(player.get("show") or player.get("from") or line.get("from"))
    return name or ("线路%d" % (index + 1))


def _pick_episode(line, nid):
    urls = line.get("urls")
    if not isinstance(urls, list) or not urls:
        return ""
    index = _to_int(nid, 1) - 1
    if index < 0 or index >= len(urls):
        return ""
    item = urls[index]
    if isinstance(item, dict):
        return _clean(item.get("url"))
    if isinstance(item, str):
        return _clean(item)
    return ""


def _play_url_of(vod_id, sid, nid):
    """实时取某一集的播放地址，链接过期也不会影响。"""
    info = _detail_info(vod_id)
    lines = info.get("vod_play_list")
    if not isinstance(lines, list) or not lines:
        return ""
    for line in lines:
        if not isinstance(line, dict):
            continue
        if _clean(line.get("sid")) == _clean(sid):
            url = _pick_episode(line, nid)
            if url:
                return url
    for line in lines:
        if not isinstance(line, dict):
            continue
        url = _pick_episode(line, nid)
        if url:
            return url
    return ""


def _play_page_url(vod_id, sid, nid):
    return "%s/index.php/vod/play/id/%s/sid/%s/nid/%s.html" % (
        SITE,
        vod_id or "0",
        sid or "1",
        nid or "1",
    )


# ---------------------------------------------------------------- 主类

class Spider(_BaseSpider):
    def getName(self):
        return "花视界"

    def init(self, extend=""):
        return None

    def destroy(self):
        return None

    def isVideoFormat(self, url):
        text = str(url or "").lower()
        if not text:
            return False
        for key in (".m3u8", ".mp4", ".flv", ".mkv", ".ts"):
            if key in text:
                return True
        return False

    def manualVideoCheck(self):
        return False

    def getDependence(self):
        return []

    def homeContent(self, filter):
        classes = []
        filters = {}
        for cat in CATEGORY_TREE:
            classes.append({"type_id": cat["type_id"], "type_name": cat["type_name"]})
            options = []
            for name, value in cat["sub"]:
                options.append({"n": name, "v": value})
            filters[cat["type_id"]] = (
                [{"key": "sub", "name": "栏目", "value": options}] if options else []
            )
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        info = _api("/vod/get_list", {"limit": PAGE_SIZE, "offset": 0, "orderby": ORDERBY}, ttl=120)
        rows = info.get("rows") if isinstance(info, dict) else None
        return {"list": _items_of(rows)}

    def categoryContent(self, tid, pg, filter, extend):
        page = max(1, _to_int(pg, 1))
        base = _clean(tid) or "1"
        if not isinstance(extend, dict):
            if isinstance(extend, str) and extend:
                try:
                    extend = json.loads(extend)
                except Exception:
                    extend = {}
            else:
                extend = {}
        chosen = base
        sub = _clean(extend.get("sub"))
        if sub and sub in _KNOWN_IDS:
            chosen = sub
        if chosen not in _KNOWN_IDS:
            chosen = "1"
        params = {
            "type_id": chosen,
            "limit": PAGE_SIZE,
            "offset": (page - 1) * PAGE_SIZE,
            "orderby": ORDERBY,
        }
        info = _api("/vod/get_list", params, ttl=90)
        rows = info.get("rows") if isinstance(info, dict) else None
        total = info.get("total") if isinstance(info, dict) else 0
        items = _items_of(rows)
        if not items and _to_int(total) > 0:
            total = 0
        return {
            "page": page,
            "pagecount": _page_count(total),
            "limit": PAGE_SIZE,
            "total": _to_int(total),
            "list": items,
        }

    def searchContent(self, key, quick=False, pg="1"):
        page = max(1, _to_int(pg, 1))
        word = _clean(key)
        if not word:
            return {"page": page, "pagecount": 1, "limit": PAGE_SIZE, "total": 0, "list": []}
        info = _api(
            "/search/index",
            {"module": "all", "limit": PAGE_SIZE, "page": page, "wd": word},
            ttl=120,
        )
        node = info.get("vod") if isinstance(info, dict) else None
        if not isinstance(node, dict):
            node = {}
        rows = node.get("list")
        total = node.get("total")
        items = _items_of(rows)
        return {
            "page": page,
            "pagecount": _page_count(total),
            "limit": PAGE_SIZE,
            "total": _to_int(total),
            "list": items,
        }

    def detailContent(self, ids):
        raw = ids[0] if isinstance(ids, (list, tuple)) and ids else ids
        vod_id, _, _ = _untoken(raw)
        if not vod_id:
            nums = re.findall(r"\d+", str(raw or ""))
            vod_id = nums[0] if nums else ""
        if not vod_id:
            return {"list": []}
        info = _detail_info(vod_id)
        play_from = []
        play_url = []
        lines = info.get("vod_play_list")
        if isinstance(lines, list):
            for index, line in enumerate(lines):
                if not isinstance(line, dict):
                    continue
                sid = _clean(line.get("sid")) or str(index + 1)
                flag = _line_flag(line, index).replace("$", " ").replace("#", " ")
                urls = line.get("urls")
                episodes = []
                if isinstance(urls, list):
                    for order, entry in enumerate(urls):
                        if isinstance(entry, dict):
                            ep_name = _clean(entry.get("name")) or ("第%d集" % (order + 1))
                            ep_url = _clean(entry.get("url"))
                        elif isinstance(entry, str):
                            ep_name = "第%d集" % (order + 1)
                            ep_url = _clean(entry)
                        else:
                            continue
                        if not ep_url:
                            continue
                        ep_name = ep_name.replace("$", " ").replace("#", " ")
                        episodes.append("%s$%s" % (ep_name, _token(vod_id, sid, order + 1)))
                if episodes:
                    play_from.append(flag or ("线路%d" % (index + 1)))
                    play_url.append("#".join(episodes))
        result = {
            "vod_id": vod_id,
            "vod_name": _clean(info.get("vod_name") or info.get("name")),
            "vod_pic": _abs_url(info.get("vod_pic") or info.get("pic")),
            "vod_year": _clean(info.get("vod_year")),
            "vod_area": _clean(info.get("vod_area")),
            "vod_director": _clean(info.get("vod_director")),
            "vod_actor": _clean(info.get("vod_actor")),
            "vod_remarks": _clean(info.get("vod_remarks")),
            "vod_content": _clean(info.get("vod_blurb") or info.get("vod_behind")),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [result]}

    def playerContent(self, flag, id, vipFlags=None):
        vod_id, sid, nid = _untoken(id)
        url = ""
        try:
            url = _play_url_of(vod_id, sid, nid)
        except Exception:
            url = ""
        if url.startswith("http://") or url.startswith("https://"):
            return {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": url,
                "header": PLAY_HEADERS,
            }
        # 直链接口抽风时退回网页解析，至少有兜底
        return {
            "parse": 1,
            "jx": 0,
            "playUrl": "",
            "url": _play_page_url(vod_id, sid, nid),
            "header": PLAY_HEADERS,
        }
