"""Resolve an explicitly described bird group with an optional bilingual taxonomy."""
import json
import re
from functools import lru_cache
from . import catalog


@lru_cache(maxsize=1)
def registry():
    def read(name, default):
        if catalog.DATA_DIR is None or not (catalog.DATA_DIR / name).is_file():
            return default
        return json.loads((catalog.DATA_DIR / name).read_bytes())

    families = read("family_name_map.json", {"zh2sci": {}})["zh2sci"]
    groups = read("ecological_group_definitions.json", [])
    names = {name.removesuffix("科"): "family:"+latin for name,latin in families.items()
             if name.endswith("科") and name != "科" and isinstance(latin,str)}
    for group in groups:
        names.update({alias:group["group_id"] for alias in group["aliases"]})
    if not names:
        return {}, groups, re.compile(r"(?!)")
    aliases = "|".join(re.escape(s) for s in sorted(names,key=lambda s:(-len(s),s)))
    # A family noun has to be the head of the description or the object of
    # "which kind". Never extract a family from an arbitrary species name.
    lexical = re.compile(r"(?:哪一?[种类]|哪种|哪类|一只|的|^)(?:[大小]|白色?|黑色?|灰色?)?"
                         r"(?P<group>"+aliases+r")(?:科|类|子)?"
                         r"(?=$|[，。？！、,?!\s在正飞站停落游叫])")
    return names, groups, lexical


def noun_phrases(text):
    names, _, lexical = registry()
    for match in lexical.finditer(text):
        prefix=text[max(0,match.start()-8):match.start()]
        if re.search(r"(?:像|似|猜|仿佛|可能|不像|不是|排除)[^，。；、！？]{0,4}$",prefix):
            continue
        yield names[match["group"]], match.start("group"), match.end("group")


def member_groups(bird):
    families, groups, _ = registry()
    family = str(bird.get("familyZh") or "")
    scientific = families.get(family.removesuffix("科"), "").removeprefix("family:") if family.endswith("科") else family
    values = {"family:"+scientific} if scientific else set()
    order=bird.get("orderZh","")
    for group in groups:
        if order in group.get("orders",()) or scientific in group.get("families",()) or family in group.get("families",()):
            values.add(group["group_id"])
    return values
