"""Run under the staged Python with the stage path and optional dual-feed replay."""
from pathlib import Path
import sys
import unittest


class FeedRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global av, np, cv2, read_frames, rm
        stage = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(stage))
        from refine import av, np, cv2, read_frames
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import render_mask as rm
        cls.source = Path(sys.argv[2]) if len(sys.argv)>2 else stage.parent/'cross.mp4'

    def sample(self):
        if not self.source.is_file():
            self.skipTest('Pass the dual-feed replay to test source imagery')
        return next(read_frames(self.source,12.12,12.2))[0].to_ndarray(format='rgb24')

    def test_modes_and_blank_feed(self):
        self.assertEqual(rm.FeedMask('off').boxes(None,0),())
        self.assertEqual(rm.FeedMask('strict').boxes(None,0),(rm.STRICT,))
        for level in (0,30,120,255):
            frame = av.VideoFrame.from_ndarray(np.full((720,1280),level,np.uint8),format='gray')
            self.assertFalse(rm.FeedMask('smart').boxes(frame,0))

    def test_non_chinese_and_four_rows_at_both_resolutions(self):
        # Replace all original text by arbitrary glyph patterns, including
        # a tall accent and a final stroke by the far edge of the backing.
        sample = self.sample()
        source = np.full_like(sample,170)
        for i in range(4):
            y = 996-i*66
            source[y-9:y+46,702:1216] = [26+i*4,30,33]
            source[y:y+38,724:794] = sample[996:1034,724:794]
            source[y+1:y+36,806:1197:7] = 255
        for w,h in ((1920,1080),(1280,720)):
            rgb = cv2.resize(source,(w,h),interpolation=cv2.INTER_AREA)
            frame = av.VideoFrame.from_ndarray(rgb,format='rgb24')
            boxes = rm.FeedMask('smart').boxes(frame,0)
            self.assertEqual(len(boxes),4)
            original = rgb.copy()
            rm.paint(rgb,boxes)
            s = w/1920
            for i in range(4):
                y = 996-i*66
                icon = np.s_[round(y*s):round((y+36)*s),round(724*s):round(792*s)]
                np.testing.assert_array_equal(rgb[icon],original[icon])
                body = rgb[round(y*s):round((y+37)*s),round(802*s):round(1198*s)]
                self.assertTrue(np.all(body == [26+i*4,30,33]))

    def test_icon_without_dark_bar_is_not_a_row(self):
        sample = self.sample()
        source = np.full_like(sample,210)
        source[996:1034,724:760] = sample[996:1034,724:760]
        frame = av.VideoFrame.from_ndarray(source,format='rgb24')
        self.assertFalse(rm.FeedMask('smart').boxes(frame,0))

    def test_translucent_rows_on_identical_baselines_leave_no_gap(self):
        boxes = list(rm._boxes([(724,996),(468,996)]))
        for x in range(546,1198):
            self.assertTrue(any(a<=x<c and b<1010<d for a,b,c,d in boxes))
        self.assertTrue(all(a >= 536 for a,_,_,_ in boxes))

    def test_slide_and_rising_icon(self):
        if not self.source.is_file():
            self.skipTest('Pass the dual-feed replay to test source imagery')
        mask = rm.FeedMask('smart')
        seen = set()
        # Icon and visible glyph locations independently inspected on cross.mp4.
        anchors = {710:(366,996,489),712:(468,996,591),714:(606,996,729),
                   716:(708,989,832),717:(724,973,848),718:(724,953,848),
                   719:(724,937,848),720:(724,930,848),723:(724,930,848)}
        for frame,t in read_frames(self.source,11.80,12.12):
            index = round(t*60)
            boxes = mask.boxes(frame,t)
            if index not in anchors:
                continue
            x,y,text = anchors[index]
            seen.add(index)
            self.assertTrue(any(a<=text and b<=y and c>=text+295 and d>=y+36
                                for a,b,c,d in boxes), (index,boxes))
            raw = frame.to_ndarray(format='rgb24')
            result = raw.copy()
            rm.paint(result,boxes)
            icon = np.s_[y+2:y+36,x+3:x+67]
            np.testing.assert_array_equal(raw[icon],result[icon])
            if 716<=index<=718:
                self.assertTrue(any(a<650 and b<1005 and c>650 and d>1005 for a,b,c,d in boxes))
        self.assertEqual(seen,set(anchors))


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
