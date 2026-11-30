import ast
import __future__
import json
import os
from pathlib import Path
import struct
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT = os.environ.get('OAS_SHIKIGAMI_COLLECTION_SCREENSHOT')


def share_rule():
    return next(
        rule
        for rule in json.loads((ROOT / 'tasks/WeeklyTrifles/collect/image.json').read_text(encoding='utf-8'))
        if rule['itemName'] == 'wt_share'
    )


class WeeklyTriflesShareTest(unittest.TestCase):
    def test_template_size_and_generated_rule_match_source(self):
        rule = share_rule()
        raw = (ROOT / 'tasks/WeeklyTrifles/collect' / rule['imageName']).read_bytes()
        x, y, w, h = map(int, rule['roiFront'].split(','))
        rx, ry, rw, rh = map(int, rule['roiBack'].split(','))
        self.assertEqual(struct.unpack('!II', raw[16:24]), (w, h))
        self.assertTrue(0 <= rx <= x < x + w <= rx + rw <= 1280)
        self.assertTrue(0 <= ry <= y < y + h <= ry + rh <= 720)

        tree = ast.parse((ROOT / 'tasks/WeeklyTrifles/assets.py').read_text(encoding='utf-8'))
        assignment = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'I_WT_SHARE' for t in node.targets)
        )
        actual = {kw.arg: ast.literal_eval(kw.value) for kw in assignment.value.keywords}
        self.assertEqual(
            actual,
            dict(
                roi_front=tuple(map(int, rule['roiFront'].split(','))),
                roi_back=tuple(map(int, rule['roiBack'].split(','))),
                threshold=rule['threshold'],
                method=rule['method'],
                file='./tasks/WeeklyTrifles/collect/' + rule['imageName'],
            ),
        )

    def test_page_definition_uses_share_button(self):
        source = (ROOT / 'tasks/WeeklyTrifles/page.py').read_text(encoding='utf-8')
        self.assertIn('page_shikigami_collection = Page(WeeklyTriflesAssets.I_WT_SHARE)', source)
        self.assertIn('key="page_shikigami_collection->page_shikigami_share"', source)

    @unittest.skipUnless(SCREENSHOT, '设置 OAS_SHIKIGAMI_COLLECTION_SCREENSHOT 后回放新版式神图鉴截图')
    def test_new_shikigami_collection_screenshot_recognition(self):
        import cv2
        import numpy as np

        tree = ast.parse((ROOT / 'module/image/runtime.py').read_text(encoding='utf-8'))
        runtime = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ImageRuntime')
        methods = [
            n
            for n in runtime.body
            if isinstance(n, ast.FunctionDef)
            and n.name in ('_crop', '_template_image_invalid', '_template_match_image')
        ]
        cls = ast.ClassDef(name='Matcher', bases=[], keywords=[], body=methods, decorator_list=[])
        scope = {'cv2': cv2, 'np': np, 'logger': SimpleNamespace(debug=lambda *_: None, error=lambda *_: None)}
        exec(
            compile(
                ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])),
                '<image-runtime>',
                'exec',
                flags=__future__.annotations.compiler_flag,
            ),
            scope,
        )
        matcher = scope['Matcher']()
        rule = share_rule()
        image = cv2.imread(SCREENSHOT)
        self.assertIsNotNone(image)
        if (image.shape[1], image.shape[0]) != (1280, 720):
            image = cv2.resize(image, (1280, 720), interpolation=cv2.INTER_CUBIC)
        template = cv2.imread(str(ROOT / 'tasks/WeeklyTrifles/collect' / rule['imageName']))
        self.assertIsNotNone(template)
        roi_back = list(map(int, rule['roiBack'].split(',')))
        fx, fy, fw, fh = map(int, rule['roiFront'].split(','))

        matched, score, matched_roi = matcher._template_match_image(
            image, template, roi_back, rule['threshold'], 'wt_share'
        )
        self.assertTrue(matched, f'新版式神图鉴分享按钮应识别成功，当前分数：{score:.4f}')
        self.assertEqual(matched_roi, [fx, fy, fw, fh])

        # 模拟收集进度文字变短/变长导致分享按钮水平偏移，仍应在 roi_back 内命中并返回实际位置。
        bg_sample = image[fy + 4, fx + fw + 10].copy()
        shifted = image.copy()
        shifted[fy - 5 : fy + fh + 5, fx - 5 : fx + fw + 5] = bg_sample
        shifted_x = fx - 50
        shifted[fy : fy + fh, shifted_x : shifted_x + fw] = template
        matched_shift, score_shift, shifted_roi = matcher._template_match_image(
            shifted, template, roi_back, rule['threshold'], 'wt_share_shifted'
        )
        self.assertTrue(matched_shift, f'水平偏移后的分享按钮仍应命中，当前分数：{score_shift:.4f}')
        self.assertEqual(shifted_roi, [shifted_x, fy, fw, fh])

        # 去掉分享按钮后，不应在搜索区域内误判命中。
        no_icon = image.copy()
        no_icon[fy - 5 : fy + fh + 5, fx - 5 : fx + fw + 5] = bg_sample
        matched_none, score_none, _ = matcher._template_match_image(
            no_icon, template, roi_back, rule['threshold'], 'wt_share_none'
        )
        self.assertFalse(matched_none, f'缺少分享按钮时不应误判，当前分数：{score_none:.4f}')


if __name__ == '__main__':
    unittest.main()
