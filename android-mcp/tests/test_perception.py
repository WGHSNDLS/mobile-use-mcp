"""Tests for UI hierarchy parsing, bounds math, and SoM annotation."""

from PIL import Image

from phone_mcp.observe import _draw_som_overlay, parse_bounds, parse_hierarchy_xml

SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.demo" clickable="false" enabled="true" bounds="[0,0][1080,2400]">
    <node index="0" text="搜索聊天记录" resource-id="com.demo:id/search_box" class="android.widget.EditText" package="com.demo" clickable="true" enabled="true" focusable="true" bounds="[48,140][1032,248]" />
    <node index="1" text="发送" resource-id="com.demo:id/btn_send" class="android.widget.Button" package="com.demo" clickable="true" enabled="true" bounds="[860,2100][1032,2210]" />
    <node index="2" text="只读标题" resource-id="" class="android.widget.TextView" package="com.demo" clickable="false" enabled="true" bounds="[48,300][500,360]" />
    <node index="3" text="" content-desc="更多选项" resource-id="com.demo:id/more" class="android.widget.ImageButton" package="com.demo" clickable="true" enabled="true" bounds="[960,140][1040,220]" />
  </node>
</hierarchy>
"""


def test_parse_bounds_and_extract_elements() -> None:
    assert parse_bounds("[100,200][300,400]") == (100, 200, 300, 400)
    assert parse_bounds("bad") is None

    elements = parse_hierarchy_xml(SAMPLE_XML, screen_width=1080, screen_height=2400, max_elements=50)
    refs = [e.ref for e in elements]
    assert refs == ["e1", "e2", "e3", "e4"]
    assert elements[0].text == "搜索聊天记录"
    assert elements[0].short_type == "EditText"
    assert elements[1].text == "发送"
    assert elements[1].center == (946, 2155)
    assert elements[2].text == "只读标题"
    assert elements[3].content_desc == "更多选项"


def test_draw_som_overlay_creates_image() -> None:
    elements = parse_hierarchy_xml(SAMPLE_XML, screen_width=1080, screen_height=2400, max_elements=50)
    base = Image.new("RGB", (1080, 2400), (240, 240, 240))
    annotated = _draw_som_overlay(base, elements)
    assert annotated.size == (1080, 2400)
