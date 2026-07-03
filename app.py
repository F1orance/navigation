import requests
import re
from flask import Flask, render_template, request, jsonify
from openai import OpenAI

app = Flask(__name__)

AMAP_KEY = "627a82c58f95b5f1b376df3aaaedc0c8"
AMAP_BASE = "https://restapi.amap.com/v3"
HOME_LOCATION = "120.086700,30.334703"
HOME_ADDRESS = "浙江省杭州市余杭区西田城"

LLM_CLIENT = OpenAI(
    api_key="sk-4b678a7de6d34b878356518397592170",
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
)
LLM_MODEL = "qwen2.5-32b-instruct"


def call_amap(endpoint, params):
    params["key"] = AMAP_KEY
    try:
        r = requests.get(f"{AMAP_BASE}{endpoint}", params=params, timeout=10)
        return r.json()
    except Exception as e:
        return {"status": "0", "info": str(e)}


def geocode(address):
    return call_amap("/geocode/geo", {"address": address, "city": "杭州"})


def search_poi(keywords, city="杭州"):
    return call_amap("/place/text", {"keywords": keywords, "city": city, "offset": 5})


def search_around(location, keywords="", types="餐饮|风景名胜|购物", radius=1000):
    return call_amap("/place/around", {
        "location": location, "radius": radius,
        "keywords": keywords, "types": types, "offset": 10
    })


def walking_direction(origin, destination):
    return call_amap("/direction/walking", {
        "origin": origin, "destination": destination
    })


def driving_direction(origin, destination):
    return call_amap("/direction/driving", {
        "origin": origin, "destination": destination, "extensions": "all"
    })


def transit_direction(origin, destination, city="杭州"):
    return call_amap("/direction/transit/integrated", {
        "origin": origin, "destination": destination, "city": city
    })


def parse_steps(raw_steps):
    """解析步行/驾车的步骤列表"""
    steps = []
    for s in raw_steps:
        road = s.get("road", "")
        if isinstance(road, list):
            road = road[0] if road else ""
        steps.append({
            "instruction": s.get("instruction", ""),
            "road": road,
            "distance": s.get("distance", "0"),
            "duration": int(s.get("duration", 0)) // 60,
        })
    return steps


def get_walking_route(origin, dest):
    data = walking_direction(origin, dest)
    if data.get("status") == "1" and data.get("route", {}).get("paths"):
        p = data["route"]["paths"][0]
        return {
            "distance": p.get("distance", "0"),
            "duration": int(p.get("duration", 0)) // 60,
            "steps": parse_steps(p.get("steps", []))
        }
    return None


def get_driving_route(origin, dest):
    data = driving_direction(origin, dest)
    if data.get("status") == "1" and data.get("route", {}).get("paths"):
        p = data["route"]["paths"][0]
        return {
            "distance": p.get("distance", "0"),
            "duration": int(p.get("duration", 0)) // 60,
            "steps": parse_steps(p.get("steps", []))
        }
    return None


def get_transit_route(origin, dest, city="杭州"):
    """获取公共交通路线，解析为易读的步骤"""
    data = transit_direction(origin, dest, city)
    if data.get("status") != "1" or not data.get("route", {}).get("transits"):
        return None

    transit = data["route"]["transits"][0]  # 取第一条推荐路线
    result = {
        "distance": transit.get("distance", "0"),
        "duration": int(transit.get("duration", 0)) // 60,
        "cost": transit.get("cost", "0"),
        "segments": []
    }

    for seg in transit.get("segments", []):
        bus_info = seg.get("bus", {})
        buslines = bus_info.get("buslines", [])
        walking = seg.get("walking", {})

        if buslines:
            bl = buslines[0]
            result["segments"].append({
                "type": "transit",
                "name": bl.get("name", ""),
                "type_name": bl.get("type", ""),
                "departure": bl.get("departure_stop", {}).get("name", ""),
                "arrival": bl.get("arrival_stop", {}).get("name", ""),
                "duration": int(bl.get("duration", 0)) // 60,
                "station_count": int(bl.get("via_num", 0)) + 1,
                "distance": bl.get("distance", "0"),
            })
        elif walking:
            wsteps = walking.get("steps", [])
            if wsteps:
                result["segments"].append({
                    "type": "walking",
                    "distance": walking.get("distance", "0"),
                    "duration": int(walking.get("duration", 0)) // 60,
                    "instruction": wsteps[0].get("instruction", "步行前往") if wsteps else "",
                })

    return result


def extract_destination(text):
    patterns = [
        r"(?:去|到|前往|走去?)(.+?)(?:怎么走|多远|在哪|$)",
        r"(.+?)(?:怎么走|在哪|怎么去|有多远)",
        r"我要去(.+?)(?:$|，|。)",
        r"想去(.+?)(?:$|，|。)",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            dest = m.group(1).strip()
            if len(dest) >= 1 and dest not in ("哪", "哪里", "哪儿"):
                return dest
    return None


def is_nearby_query(text):
    keywords = ["附近", "周边", "旁边", "有什么好吃的", "有什么好玩的",
                "有什么逛", "推荐", "好吃的", "好玩的", "景点", "餐厅",
                "吃饭", "逛街", "买东西", "奶茶", "咖啡"]
    return any(kw in text for kw in keywords)


def llm_summarize(messages):
    """调用大模型做摘要/推荐"""
    try:
        resp = LLM_CLIENT.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            temperature=0.7,
            max_tokens=500,
        )
        return resp.choices[0].message.content
    except Exception as e:
        return None


def summarize_nearby(query, pois):
    """用 LLM 总结周边搜索结果"""
    poi_text = ""
    for p in pois[:8]:
        poi_text += f"- {p['name']}（{p['address']}，驾车约{p.get('drive_time','?')}分钟，{p.get('drive_distance','?')}米）\n"

    prompt = f"""你是杭州西田城商场的导航向导机器人。路人问：「{query}」

以下是搜索到的周边地点：
{poi_text}

请用口语化、热情的语气（2-3句话），总结推荐这些地点。挑2-3个最值得去的重点说一下。不要用列表，用自然段落。"""

    return llm_summarize([
        {"role": "system", "content": "你是一个商场导航向导，说话热情、简洁、口语化。"},
        {"role": "user", "content": prompt}
    ])


def summarize_navigation(dest_name, dest_address, routes, nearby):
    """用 LLM 总结三种路线并给出推荐"""
    r = routes
    route_text = ""
    if r.get("walking"):
        route_text += f"- 步行：{r['walking']['distance']}米，约{r['walking']['duration']}分钟\n"
    if r.get("driving"):
        route_text += f"- 驾车：{r['driving']['distance']}米，约{r['driving']['duration']}分钟\n"
    if r.get("transit"):
        segments_desc = " → ".join(
            f"{s.get('name', s.get('type','步行'))}" for s in r["transit"].get("segments", [])
        )
        route_text += f"- 公交/地铁：{r['transit']['distance']}米，约{r['transit']['duration']}分钟，票价{r['transit'].get('cost','?')}元。方案：{segments_desc}\n"

    nearby_text = ""
    if nearby:
        for n in nearby[:5]:
            nearby_text += f"- {n['name']}（{n.get('type','')}，{n['distance']}米内）\n"

    prompt = f"""你是杭州西田城商场的导航向导机器人。有人从西田城出发去「{dest_name}」（{dest_address}）。

三种出行方案：
{route_text}

目的地的周边设施：
{nearby_text if nearby_text else '（无周边数据）'}

请做以下分析（用口语化、自然的语气，2-4句话）：
1. 对比三种出行方式，推荐最优方案并说明理由
2. 简单提一下到了目的地有什么可逛的/可吃的

不要用列表，不要用 markdown，用自然段落像朋友聊天一样。"""

    return llm_summarize([
        {"role": "system", "content": "你是一个导航向导，说话热情、简洁、口语化，像朋友在给建议。"},
        {"role": "user", "content": prompt}
    ])


@app.route("/")
def index():
    return render_template("index.html", home_address=HOME_ADDRESS)


@app.route("/api/ask", methods=["POST"])
def ask():
    data = request.get_json()
    query = data.get("query", "").strip()
    if not query:
        return jsonify({"error": "请输入内容"})

    result = {
        "query": query,
        "type": "unknown",
        "home": {"address": HOME_ADDRESS, "location": HOME_LOCATION},
    }

    # ---- 周边搜索 ----
    if is_nearby_query(query):
        result["type"] = "nearby"

        if any(w in query for w in ["吃", "美食", "餐厅", "饭", "奶茶"]):
            types = "餐饮"
        elif any(w in query for w in ["玩", "景区", "景点", "公园"]):
            types = "风景名胜"
        elif any(w in query for w in ["逛", "买", "购物", "商场"]):
            types = "购物"
        else:
            types = "餐饮|风景名胜|购物"

        around = search_around(HOME_LOCATION, types=types)
        pois = []
        if around.get("status") == "1" and around.get("pois"):
            for p in around["pois"]:
                poi = {
                    "name": p.get("name", ""),
                    "address": p.get("address", ""),
                    "type": p.get("type", ""),
                    "distance": p.get("distance", ""),
                    "location": p.get("location", ""),
                }
                # 用驾车估算时间
                route = get_driving_route(HOME_LOCATION, poi["location"])
                if route:
                    poi["drive_time"] = route["duration"]
                    poi["drive_distance"] = route["distance"]
                pois.append(poi)

        result["pois"] = pois

        # LLM 总结
        if pois:
            result["summary"] = summarize_nearby(query, pois)

        return jsonify(result)

    # ---- 目的地导航 ----
    dest_name = extract_destination(query)
    if not dest_name:
        dest_name = query

    result["destination_name"] = dest_name

    # 地理编码
    geo = geocode(dest_name)
    dest_location = None
    if geo.get("status") == "1" and geo.get("geocodes"):
        dest_location = geo["geocodes"][0].get("location")
        result["destination_address"] = geo["geocodes"][0].get("formatted_address", "")

    if not dest_location:
        # POI 搜索补搜
        poi = search_poi(dest_name)
        if poi.get("status") == "1" and poi.get("pois"):
            p = poi["pois"][0]
            dest_location = p.get("location")
            result["destination_name"] = p.get("name", dest_name)
            result["destination_address"] = p.get("address", "")
            result["poi_type"] = p.get("type", "")

    if not dest_location:
        result["type"] = "not_found"
        return jsonify(result)

    result["destination_location"] = dest_location
    result["type"] = "navigation"

    # 三种路径规划
    result["routes"] = {
        "walking": get_walking_route(HOME_LOCATION, dest_location),
        "driving": get_driving_route(HOME_LOCATION, dest_location),
        "transit": get_transit_route(HOME_LOCATION, dest_location),
    }

    # 目的地周边搜索
    around_dest = search_around(dest_location)
    nearby_list = None
    if around_dest.get("status") == "1" and around_dest.get("pois"):
        nearby_list = []
        for p in around_dest["pois"][:6]:
            nearby_list.append({
                "name": p.get("name", ""),
                "address": p.get("address", ""),
                "type": p.get("type", ""),
                "distance": p.get("distance", ""),
            })
        result["nearby_dest"] = nearby_list

    # LLM 总结推荐
    result["summary"] = summarize_navigation(
        dest_name,
        result.get("destination_address", ""),
        result["routes"],
        nearby_list
    )

    return jsonify(result)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
