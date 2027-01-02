"""Makes the Mac companion's icons from the app's own: python "WiFi Talk Desktop/mac/make_icon.py"

WiFiTalk.icns: the iPhone icon on the macOS tile (rounded, inset by about a tenth). menu.png: the Windows tray mark in
black, 72 px for an 18 pt menu bar image (the app marks it as a template, so macOS colours it).
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
icon = Image.open(HERE.parents[1] / "ios/WiFiTalk/Assets.xcassets/AppIcon.appiconset/WiFiTalk-1024.png").convert("RGBA")
mask = Image.new("L", (3296, 3296), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, 3295, 3295], radius=740, fill=255)
tile = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
tile.paste(icon.resize((824, 824), Image.LANCZOS), (100, 100), mask.resize((824, 824), Image.LANCZOS))
tile.save(HERE / "WiFiTalk.icns")

mark = Image.open(HERE.parent / "windows/wifitalk-tray.ico").convert("RGBA").getchannel("A").resize((72, 72), Image.LANCZOS)
menu = Image.new("RGBA", (72, 72), (0, 0, 0, 255))
menu.putalpha(mark)
menu.save(HERE / "menu.png")
