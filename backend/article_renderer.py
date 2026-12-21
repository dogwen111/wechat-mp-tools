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
grid-template-columns grid-template-rows list-style-type opacity float clear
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
        if prop not in PROPERTIES and not re.fullmatch(
                r"(?:padding|margin|border)-(?:top|bottom|left|right|color|style|width)(?:-color|-width|-style)?", prop):
            continue
        if not re.fullmatch(r"""[\w\s%.,#'"()+/\-]+""", value):
            continue
        functions = re.findall(r"([\w-]+)\s*\(", value.lower())
        if all(f in ("rgb", "rgba", "hsl", "hsla", "calc", "repeat", "minmax", "min", "max") for f in functions):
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
