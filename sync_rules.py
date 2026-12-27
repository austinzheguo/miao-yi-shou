"""Validate legacy sync defaults using only the match header and recorded walls."""
from collections import Counter
import json

# Exact no-presence field set emitted by the 4.7.1 native exporter. Unknown
# protocol versions must not silently acquire a standard ruleset.
_FLAGS = set("""canJifei haveLiujumanguan haveQieshangmanguan haveBiaoDora
haveGangBiaoDora mingDoraImmediatelyOpen haveLiDora haveGangLiDora
haveSifenglianda haveSigangsanle haveSijializhi haveJiuzhongjiupai
haveSanjiahele haveToutiao haveHelelianzhuang haveHelezhongju
haveTingpailianzhuang haveTingpaizhongju haveYifa haveNanruxiru
bianjietishi haveZimosun disableMultiYukaman disableLeijiyiman""".split())
_NUMBERS = set("""timeFixed timeAdd doraCount shiduan initPoint fandian
tianbianValue liqibangValue changbangValue notingFafu1 notingFafu2
notingFafu3 jingsuanyuandian shunweima2 shunweima3 shunweima4 aiLevel
fanfu guyiMode dora3Mode beginOpenMode jiuchaoMode muyuMode openHand
xuezhandaodi huansanzhang chuanma revealDiscard fieldSpellMode zhanxing
tianmingMode disableDoubleYakuman disableCompositeYakuman enableShiti
enableNontsumoLiqi disableDoubleWindFourFu disableAngangGuoshi enableRenhe
enableBaopaiExtendSettings yongchangMode hunzhiyijiMode wanxiangxiuluoMode
beishuizhizhanMode""".split())
DEFAULTS = dict.fromkeys(_FLAGS, False) | dict.fromkeys(_NUMBERS, 0)
_WALL = Counter({str(n)+s: 4 for s in "mpsz" for n in range(1, 8 if s=="z" else 10)})
for _s in "mps":
    _WALL["5"+_s] = 3
    _WALL["0"+_s] = 1


def standard_placeholder(doc):
    h = doc.get("head") or {}
    cfg = h.get("config") or {}
    mode = cfg.get("mode") or {}
    rule = mode.get("detailRule")
    if (doc.get("exporterVersion") != "4.7.1" or rule != DEFAULTS
            or any(type(rule[k]) is not type(v) for k,v in DEFAULTS.items())):
        return False
    meta = cfg.get("meta") or {}
    if (cfg.get("category") != 2 or mode.get("mode") != 2
            or meta.get("modeId") not in (9, 12, 16)
            or meta.get("mode_id", meta["modeId"]) != meta["modeId"]
            or "detail_rule" in mode or doc.get("dojo_majsoul") is not None
            or h.get("playerCount") != 4 or len(h.get("players") or []) != 4
            or len(h.get("finalResults") or []) != 4
            or any({person.get("seat") for person in h[field]} != set(range(4))
                   for field in ("players", "finalResults"))
            or (h.get("rawHead") or {}).get("config", cfg) != cfg):
        raise ValueError("同步谱的默认规则无法核对，请确认标准四人段位场、场长及四家结算。")
    walls = [(ev.get("data") or {}).get("paishan") for ev in doc.get("actions") or []
             if ev.get("type") == "RecordNewRound"]
    rounds = [r for r in doc.get("rounds") or [] if r.get("index")]
    if not rounds or len(walls) != len(rounds) or doc.get("roundCount") != len(rounds):
        raise ValueError("同步谱的局数或原始牌山缺失，无法确认赤牌规则。")
    for i,(r,wall) in enumerate(zip(rounds,walls),1):
        if (r["index"] != i or not isinstance(wall,str) or len(wall) != 272
                or r.get("paishan",wall) != wall
                or any((e.get("data") or {}).get("paishan", wall) != wall
                       for e in r.get("events") or [] if e.get("type") == "RecordNewRound")
                or Counter(wall[j:j+2] for j in range(0,272,2)) != _WALL):
            raise ValueError(f"第 {i} 局原始牌山缺失、损坏或赤牌不符，须有万筒索各一张赤五。")
    return True


def sync_bytes(raw):
    """Serialize a newly fetched native log once. Never rewrite an existing file."""
    doc = json.loads(raw)
    if not standard_placeholder(doc):
        return raw
    h = doc["head"]
    for head in (h, h.get("rawHead") or {}):
        if head.get("config"):
            head["config"]["mode"].pop("detailRule", None)
    return json.dumps(doc, ensure_ascii=False, separators=(",",":"), allow_nan=False).encode()
