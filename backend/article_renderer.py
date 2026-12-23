"""Allow inert article layout properties and simple SVG decorations only."""
import re

PROPERTIES = set("""
color background-color background-repeat background-size background-position
font-size font-weight font-style font-family line-height letter-spacing word-spacing
text-align text-indent text-decoration text-shadow text-transform white-space
word-break overflow-wrap vertical-align display box-sizing width height max-width
min-width min-height max-height margin padding border border-radius border-collapse
border-spacing box-shadow flex flex-direction flex-wrap flex-grow flex-shrink
flex-basis justify-content align-items align-self align-content gap row-gap column-gap
overflow overflow-x overflow-y scroll-snap-type scroll-snap-align scroll-behavior
position top left right bottom z-index transform transform-origin transition
object-fit object-position aspect-ratio grid-template-columns grid-template-rows list-style-type opacity float clear
""".split())
SVG_TAGS = {"svg", "g", "path", "circle", "ellipse", "line", "rect", "polyline", "polygon"}
SVG_ATTRS = set("viewbox fill stroke stroke-width d x y x1 x2 y1 y2 width height r rx ry cx cy points opacity transform".split())
BACKGROUND = re.compile(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)""", re.I)


def layout(tag, attrs, image, *, article_root=False):
    styles = {}
    for declaration in attrs.get("style", "").split(";"):
        prop, _, value = declaration.partition(":")
        prop = prop.strip().lower()
        value = value.strip()
        if prop in ("background", "background-image"):
            match = BACKGROUND.search(value)
            if match:
                local = image(match[1])
                if local:
                    styles["background-image"] = f"url('{local}')"
                continue
            prop = "background-color"
        if prop == "position" and value not in ("relative", "absolute", "static"):
            continue
        if article_root and prop in ("overflow", "overflow-y", "overflow-x", "position", "transform"):
            continue
        if prop not in PROPERTIES and not re.fullmatch(
                r"(?:padding|margin|border)-(?:top|bottom|left|right|color|style|width)(?:-color|-width|-style)?", prop):
            continue
        if not re.fullmatch(r"""[\w\s%.,#'"()+/\-]+""", value):
            continue
        functions = re.findall(r"([\w-]+)\s*\(", value.lower())
        if all(f in ("rgb", "rgba", "hsl", "hsla", "calc", "repeat", "minmax", "min", "max", "translate", "translatex", "translatey", "scale", "rotate", "linear-gradient", "radial-gradient") for f in functions):
            styles[prop] = value
    if article_root:
        # 微信页面由脚本解除初始隐藏，RSS 阅读页移除了这些脚本。
        styles.update(opacity="1", visibility="visible")
        styles["background-color"] = "#fff"
        if styles.get("display", "").lower() in ("", "none"):
            styles["display"] = "block"
        for prop in ("height", "max-height"):
            if re.fullmatch(r"[+-]?(?:0+(?:\.0*)?|\.0+)(?:[a-zA-Z]+|%)?", styles.get(prop, "")):
                del styles[prop]
    if tag.name in SVG_TAGS:
        for name in SVG_ATTRS:
            value = attrs.get(name, "")
            if value and re.fullmatch(r"[\w\s.,#()+-]+", value) and "url" not in value.lower():
                tag["viewBox" if name == "viewbox" else name] = value
    if tag.name in ("td", "th"):
        for name in ("colspan", "rowspan"):
            if re.fullmatch(r"[1-9]\d{0,2}", attrs.get(name, "")):
                tag[name] = attrs[name]
    if tag.name == "img":
        width = attrs.get("width") or attrs.get("data-w", "")
        if re.fullmatch(r"[1-9]\d{0,4}", width):
            tag["width"] = width
            ratio = attrs.get("data-ratio", "")
            if re.fullmatch(r"[1-9]\d{0,4}", attrs.get("height", "")):
                tag["height"] = attrs["height"]
            elif re.fullmatch(r"\d{1,3}(?:\.\d+)?", ratio) and float(ratio):
                tag["height"] = str(max(1, round(float(ratio) * int(width))))
        styles.setdefault("max-width", "100%")
    if styles:
        tag["style"] = ";".join(f"{k}:{v}" for k, v in styles.items())


def inline_rules(soup, body, opener=None):
    """Inline simple layout selectors before removing external markup."""
    import tinycss2
    from backend import article_content as cache
    from urllib.parse import urljoin
    import requests

    sheets = [tag.get_text() for tag in soup.find_all("style")]
    for tag in soup.select('link[rel~="stylesheet"][href]')[:8]:
        url = urljoin("https://mp.weixin.qq.com/", tag["href"])
        if not url.startswith("https://res.wx.qq.com/") or not cache.allowed(url):
            continue
        path = cache.root() / "styles" / (cache.identifier(url) + ".css")
        try:
            if not path.exists() and opener:
                with opener(url, extra={"Accept": "text/css"}) as response:
                    if response.status_code != 200 or not response.headers.get("Content-Type", "").startswith("text/css"):
                        continue
                    data = bytearray()
                    for chunk in response.iter_content(65536):
                        data.extend(chunk)
                        if len(data) > 512 * 1024:
                            break
                    if len(data) <= 512 * 1024:
                        cache.atomic_write(path, data)
            if path.exists():
                css = path.read_text(encoding="utf8", errors="replace")
                sheets.append(BACKGROUND.sub(lambda m: 'url(' + urljoin(url, m[1]) + ')', css))
        except (OSError, requests.RequestException):
            continue
    applied = {}
    for rule in tinycss2.parse_stylesheet("\n".join(sheets)[:1024 * 1024], skip_whitespace=True):
        if rule.type != "qualified-rule":
            continue
        selector = tinycss2.serialize(rule.prelude).strip()
        if not re.fullmatch(r"[\w.#, >*-]{1,140}", selector):
            continue
        try:
            nodes = body.select(selector)
        except (ValueError, SyntaxError):
            continue
        declarations = tinycss2.serialize(rule.content)
        for node in nodes:
            applied.setdefault(id(node), []).append(declarations)
    for node in body.find_all(True):
        if id(node) in applied:
            node["style"] = ";".join(applied[id(node)] + [node.get("style", "")])
        classes = node.get("class", [])
        if any(c in classes for c in ("swiper-wrapper", "js_swiper_wrapper", "carousel-track")):
            node["style"] = node.get("style", "") + ";display:flex;overflow-x:auto;scroll-snap-type:x mandatory"
            for child in node.find_all(recursive=False):
                child["style"] = child.get("style", "") + ";flex:0 0 100%;scroll-snap-align:start"
