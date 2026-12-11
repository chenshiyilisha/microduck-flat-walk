#!/usr/bin/env python3
"""配对码扫码页：状态栏避让 + 取景框居中的静态守卫（带负对照）。

2026-12-03 两次踩坑：
  1) 扫码框居中修复 12-03 改了 XML，但 APK 还是 12-02 编的 —— 旧包没编进去 = 没修。
  2) 标题/返回箭头被状态栏压住：insets listener 把 top 写死 0、根布局
     fitsSystemWindows=true 抢先消费 insets；改 listener/去 fits 均无效，
     最后靠「读系统 status_bar_height 设 toolbar topMargin」才真机验证生效。
     我 once 把这段回退导致 bug 重现，故加守卫防再次回退。

判据（改坏必红）：
  - Kotlin 必须读 status_bar_height 并写 toolbar.topMargin（不能写死 0 / 删掉）
  - XML toolbar 必须有 layout_marginTop（无代码时的兜底）
  - 根布局不得有 fitsSystemWindows=true（会抢先吃掉 insets）
  - 取景框必须 layout_gravity=center 且 240dp（不能退回左上角）
  - 负对照：把每个关键点改坏，检查必须变红
"""
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KT = os.path.join(BASE, "app/src/main/kotlin/io/microduck/app/ble/PairScanActivity.kt")
XML = os.path.join(BASE, "app/src/main/res/layout/activity_pair_scan.xml")


def load(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def check(kt, xml):
    errs = []
    if not re.search(r'getIdentifier\(\s*"status_bar_height"', kt):
        errs.append("KT_NO_STATUS_BAR_HEIGHT")
    if not re.search(r'topMargin\s*=\s*maxOf\(', kt):
        errs.append("KT_NO_TOOLBAR_TOP_MARGIN")
    if re.search(r'setPadding\([^)]*,[^)]*,\s*0\s*,', kt):
        errs.append("KT_TOP_PADDING_ZERO_REGRESSION")
    # 必须在 toolbar 块内找 marginTop（XML 里另有 6dp 的 marginTop，不能全局搜）
    tb = re.search(r'<com\.google\.android\.material\.appbar\.MaterialToolbar[^>]*>', xml, re.S)
    if not tb or 'android:layout_marginTop=' not in tb.group(0):
        errs.append("XML_NO_TOOLBAR_MARGIN_FALLBACK")
    # 根布局开标签（<FrameLayout ...>）不得有 fitsSystemWindows；
    # 不能取 xml.find(">")——那是 XML 声明的 >，会漏检（守卫自身假绿 12-03）。
    rm = re.search(r'<FrameLayout\b[^>]*>', xml, re.S)
    if not rm or "fitsSystemWindows" in rm.group(0):
        errs.append("XML_ROOT_FITS_SYSTEM_WINDOWS")
    frame = re.search(
        r'<View\s[^>]*layout_width="240dp"[^>]*layout_height="240dp"[^>]*'
        r'layout_gravity="center"[^>]*>', xml, re.S)
    if not frame:
        errs.append("XML_SCAN_FRAME_NOT_CENTERED")
    # 负对照：框外面不得再套同尺寸 match_parent FrameLayout（旧版假居中）
    if re.search(r'<FrameLayout[^>]*layout_width="match_parent"[^>]*layout_height="match_parent"[^>]*layout_gravity="center"', xml, re.S):
        errs.append("XML_REDUNDANT_NESTED_FRAME")
    return errs


def main():
    kt, xml = load(KT), load(XML)
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    ck("real_files_clean", not check(kt, xml))

    # 负对照：每个关键点改坏，检查必须变红
    bad = kt.replace('getIdentifier("status_bar_height"', 'getIdentifier("nonexistent_key"')
    ck("neg_no_status_bar_height", bool(check(bad, xml)))
    bad = kt.replace("lp.topMargin = maxOf(lp.topMargin, barH)", "lp.topMargin = 0")
    ck("neg_zero_top_margin", bool(check(bad, xml)))
    bad = xml.replace('android:layout_marginTop="32dp"', "")
    ck("neg_no_xml_fallback", bool(check(kt, bad)))
    bad = xml.replace("<FrameLayout xmlns:android=", '<FrameLayout android:fitsSystemWindows="true" xmlns:android=', 1)
    ck("neg_fits_system_windows", bool(check(kt, bad)))
    bad = xml.replace('android:layout_gravity="center"\n        android:background="@drawable/qr_frame"', 'android:background="@drawable/qr_frame"')
    ck("neg_frame_not_centered", bool(check(kt, bad)))

    for n, ok in checks:
        print("  %-28s %s" % (n, "PASS" if ok else "FAIL"))
    all_ok = all(p for _, p in checks)
    print("PAIR_SCAN_STATUSBAR_GUARD %s (%d/%d)" %
          ("ALL_PASS" if all_ok else "FAILED",
           sum(1 for _, p in checks if p), len(checks)))
    return 0 if all_ok else 2


if __name__ == "__main__":
    sys.exit(main())
